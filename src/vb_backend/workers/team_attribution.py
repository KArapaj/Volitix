"""
Team attribution: assigns detections to teams based on jersey color clustering.

The camera films from the back of the court, so spatial (left/right of net)
attribution is meaningless. Instead we rely on Pass 3 jersey color detection:
  1. During video processing, Pass 3 collects jersey colors and clusters them
     into two teams via K-means(k=2).
  2. Each action detection is assigned to a team by matching the closest player's
     jersey color to the nearest cluster center.
  3. The court-config PUT endpoint allows renaming teams and re-mapping existing
     jersey_team labels to user-chosen names.

If jersey color clustering is unavailable or has weak confidence (silhouette
score < 0.3), all detections get team=null rather than broken spatial labels.
"""
from typing import Dict, List, Tuple, Any, Optional

import numpy as np

# Actions to attribute (excludes ball)
ACTION_CLASSES = {"spike", "block", "set", "receive", "serve"}

# Minimum silhouette score for trusting jersey color clustering
MIN_SILHOUETTE_SCORE = 0.3


def attribute_teams_by_jersey_color(
    detections_json: Dict[str, List[Dict]],
    player_tracking_json: Optional[Dict[str, Any]],
    team_a_name: str = "Team A",
    team_b_name: str = "Team B",
) -> Tuple[Dict[str, List[Dict]], Dict[str, Dict[str, int]], Dict[str, Any]]:
    """
    Assign team labels to detections using jersey color clustering results.

    If player_tracking_json is unavailable or clustering quality is weak
    (silhouette_score < 0.3), all detection team fields are set to None
    and the method is reported as "unavailable".

    If clustering is available, detections that already have a ``jersey_team``
    field (set during Pass 3) get mapped: "team_a" -> team_a_name,
    "team_b" -> team_b_name.  Detections without ``jersey_team`` get "unknown".

    Args:
        detections_json: frame_number (str) -> list of detection dicts
        player_tracking_json: Pass 3 result stored in DB (may be None)
        team_a_name: Display name for team A (from user court config)
        team_b_name: Display name for team B (from user court config)

    Returns:
        Tuple of:
          - updated detections_json (team field set on each action detection)
          - team_stats dict: {team_name: {action_class: count}}
          - attribution_meta dict with method, confidence, team names
    """
    # Check if jersey color clustering is available and reliable
    if not _is_clustering_available(player_tracking_json):
        # Clear all team fields — do not use broken spatial attribution
        for frame_str, dets in detections_json.items():
            for det in dets:
                class_name = det.get("class_name", "").lower()
                if class_name in ACTION_CLASSES:
                    det["team"] = None
        meta = {
            "method": "unavailable",
            "confidence": "unavailable",
            "team_a_name": team_a_name,
            "team_b_name": team_b_name,
            "reason": _get_unavailable_reason(player_tracking_json),
        }
        return detections_json, {}, meta

    # Determine confidence level from silhouette score
    silhouette = player_tracking_json.get("silhouette_score", 0.0)
    if silhouette > 0.5:
        confidence_label = "strong"
    elif silhouette > 0.3:
        confidence_label = "moderate"
    else:
        confidence_label = "weak"

    # Map jersey_team labels to user-chosen team names
    team_name_map = {
        "team_a": team_a_name,
        "team_b": team_b_name,
    }

    team_stats: Dict[str, Dict[str, int]] = {
        team_a_name: {},
        team_b_name: {},
        "unknown": {},
    }

    for frame_str, dets in detections_json.items():
        for det in dets:
            class_name = det.get("class_name", "").lower()
            if class_name not in ACTION_CLASSES:
                continue

            jersey_team = det.get("jersey_team")
            if jersey_team and jersey_team in team_name_map:
                det["team"] = team_name_map[jersey_team]
            else:
                det["team"] = "unknown"

            # Update stats
            team = det["team"]
            if team not in team_stats:
                team_stats[team] = {}
            team_stats[team][class_name] = team_stats[team].get(class_name, 0) + 1

    # Remove empty stat entries
    team_stats = {k: v for k, v in team_stats.items() if v}

    meta = {
        "method": "jersey_color",
        "confidence": confidence_label,
        "silhouette_score": silhouette,
        "team_a_name": team_a_name,
        "team_b_name": team_b_name,
        "team_a_color_rgb": player_tracking_json.get("team_a_color_rgb"),
        "team_b_color_rgb": player_tracking_json.get("team_b_color_rgb"),
    }

    return detections_json, team_stats, meta


def _is_clustering_available(player_tracking_json: Optional[Dict]) -> bool:
    """Check if jersey color clustering data exists and is reliable."""
    if not player_tracking_json:
        return False
    if not player_tracking_json.get("color_clustering_used", False):
        return False
    silhouette = player_tracking_json.get("silhouette_score", 0.0)
    if silhouette < MIN_SILHOUETTE_SCORE:
        return False
    return True


def _get_unavailable_reason(player_tracking_json: Optional[Dict]) -> str:
    """Return a human-readable reason why jersey color attribution is unavailable."""
    if not player_tracking_json:
        return "Player tracking data not available (Pass 3 may not have run yet)"
    if not player_tracking_json.get("color_clustering_used", False):
        return "Jersey color clustering did not produce results (too few player detections)"
    silhouette = player_tracking_json.get("silhouette_score", 0.0)
    if silhouette < MIN_SILHOUETTE_SCORE:
        return (
            f"Jersey color clustering quality too low "
            f"(silhouette score {silhouette:.2f} < {MIN_SILHOUETTE_SCORE})"
        )
    return "Unknown reason"


def compute_detection_jersey_team(
    det_bbox: Dict[str, float],
    player_bboxes: List[Dict[str, Any]],
    team_a_color_hsv: Optional[List[float]] = None,
    team_b_color_hsv: Optional[List[float]] = None,
    player_colors: Optional[List[Optional[np.ndarray]]] = None,
) -> Optional[str]:
    """
    For a single action detection, find the closest overlapping player and
    assign a team based on that player's jersey color.

    Uses IoU overlap (>0.3) between the action detection bbox and player bboxes.
    If multiple players overlap, picks the one with highest IoU.
    Then compares that player's jersey color to team_a and team_b color centers.

    Args:
        det_bbox: Action detection bbox {x1, y1, x2, y2}
        player_bboxes: List of player detection bbox dicts {x1, y1, x2, y2}
        team_a_color_hsv: HSV center for team A cluster (from detect_team_colors)
        team_b_color_hsv: HSV center for team B cluster
        player_colors: Parallel list of HSV dominant colors per player (None if extraction failed)

    Returns:
        "team_a", "team_b", or None if no match found
    """
    if not player_bboxes or team_a_color_hsv is None or team_b_color_hsv is None:
        return None

    best_iou = 0.0
    best_idx = -1

    for i, p_bbox in enumerate(player_bboxes):
        iou = _compute_iou(det_bbox, p_bbox)
        if iou > best_iou:
            best_iou = iou
            best_idx = i

    if best_iou < 0.15 or best_idx < 0:
        return None

    if player_colors is None or best_idx >= len(player_colors):
        return None

    color = player_colors[best_idx]
    if color is None:
        return None

    # Compare to team centers
    dist_a = np.linalg.norm(color - np.array(team_a_color_hsv))
    dist_b = np.linalg.norm(color - np.array(team_b_color_hsv))

    return "team_a" if dist_a <= dist_b else "team_b"


def _compute_iou(box_a: Dict[str, float], box_b: Dict[str, float]) -> float:
    """Compute Intersection-over-Union between two bounding boxes."""
    x1 = max(box_a["x1"], box_b["x1"])
    y1 = max(box_a["y1"], box_b["y1"])
    x2 = min(box_a["x2"], box_b["x2"])
    y2 = min(box_a["y2"], box_b["y2"])

    if x2 <= x1 or y2 <= y1:
        return 0.0

    intersection = (x2 - x1) * (y2 - y1)
    area_a = (box_a["x2"] - box_a["x1"]) * (box_a["y2"] - box_a["y1"])
    area_b = (box_b["x2"] - box_b["x1"]) * (box_b["y2"] - box_b["y1"])
    union = area_a + area_b - intersection

    return intersection / union if union > 0 else 0.0


# ---- Legacy spatial attribution (kept for reference, no longer used) ----

AMBIGUITY_MARGIN = 0.05


def attribute_teams(
    detections_json: Dict[str, List[Dict]],
    court_config: Dict,
    fps: float = 30.0,
) -> Tuple[Dict[str, List[Dict]], Dict[str, Dict[str, int]]]:
    """
    DEPRECATED: Spatial team attribution based on net position.

    This method is no longer used because the camera films from the back of
    the court, making left/right net-position attribution meaningless.
    Kept for backward compatibility but should not be called in new code.

    Use attribute_teams_by_jersey_color() instead.
    """
    net_pos = court_config["net_position"]["value"]  # normalized 0-1
    net_type = court_config["net_position"].get("type", "vertical_line")
    team_left = court_config.get("team_left", "Team A")
    team_right = court_config.get("team_right", "Team B")
    side_switches = sorted(
        court_config.get("side_switches", []),
        key=lambda s: s["frame"]
    )
    frame_width = court_config.get("frame_width", 1920)
    frame_height = court_config.get("frame_height", 1080)

    team_stats: Dict[str, Dict[str, int]] = {
        team_left: {},
        team_right: {},
        "ambiguous": {},
    }

    def get_current_sides(frame_num: int):
        switches_before = sum(1 for s in side_switches if s["frame"] <= frame_num)
        if switches_before % 2 == 0:
            return team_left, team_right
        else:
            return team_right, team_left

    for frame_str, dets in detections_json.items():
        frame_num = int(frame_str)
        left_team, right_team = get_current_sides(frame_num)

        for det in dets:
            class_name = det.get("class_name", "").lower()
            if class_name not in ACTION_CLASSES:
                continue

            bbox = det.get("bbox", {})
            if not bbox:
                det["team"] = "ambiguous"
                continue

            if net_type == "vertical_line":
                center = (bbox["x1"] + bbox["x2"]) / 2
                normalized_center = center / frame_width
            else:
                center = (bbox["y1"] + bbox["y2"]) / 2
                normalized_center = center / frame_height

            if abs(normalized_center - net_pos) < AMBIGUITY_MARGIN:
                det["team"] = "ambiguous"
            elif normalized_center < net_pos:
                det["team"] = left_team
            else:
                det["team"] = right_team

            team = det["team"]
            if team not in team_stats:
                team_stats[team] = {}
            team_stats[team][class_name] = team_stats[team].get(class_name, 0) + 1

    return detections_json, team_stats
