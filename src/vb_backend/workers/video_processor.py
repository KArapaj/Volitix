"""
Background video processing worker.
Two-pass architecture:
  Pass 1: Classify video segments as play/no-play/service using VideoMAE (16-frame native windows)
          → filter_short_segments()       Rule 1: merge sub-threshold segments
          → validate_segment_sequence()   Rule 0: game-logic boundary corrections
          → insert_speculative_services() Rule 2A: synthetic service insertion
  Pass 2: Run action detection only on play/service segments

Service detection is enhanced by combining both classifiers.
"""
import copy
import cv2
import sys
from datetime import datetime
from collections import defaultdict
from pathlib import Path
from typing import List, Dict, Tuple, Any, Optional
import numpy as np


# Add src directory to path for imports (3 levels up: workers -> vb_backend -> src)
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from ml_manager.ml_manager import MLManager
from ml_manager.enums import GameState

from ..core.config import UPLOADS_DIR, resolve_project_path

# Module-level singleton — loaded once, reused across all jobs in the same worker process
_ml_manager: MLManager | None = None


def get_ml_manager() -> MLManager:
    global _ml_manager
    if _ml_manager is None:
        _ml_manager = MLManager()
    return _ml_manager



# Configuration for two-pass processing
SEGMENT_FRAMES = 48  # Frames fed to VideoMAE per window (sub-sampled to 16 internally)
CLASSIFICATION_STEP = 32  # 16-frame overlap between adjacent windows — reduces fragmented short segments
ACTION_DETECTION_STEP = 3     # Process every 3rd frame within play segments (Pass 2)
SERVICE_CONFIDENCE_BOOST = 0.20  # Confidence boost for serve when game state is "service"
ACTION_COOLDOWN_FRAMES = 15  # ~0.5s at 30fps - same action within this window = one event

# Per-class cooldown overrides (frames). Serves are single events that persist visually
# across many frames, so they need a much longer dedup window than rally actions.
CLASS_COOLDOWN_OVERRIDES = {
    "serve": 120,  # ~4s at 30fps — a serve happens at most once per rally
}
ACTION_COUNT_MIN_CONFIDENCE = 0.35  # Only count actions with confidence >= this for stats
SKIP_CONFIDENCE_THRESHOLD = 0.85  # Only skip no-play segments if confidence > this
BOUNDARY_BUFFER_FRAMES = 60  # ~2s at 30fps - buffer around play/service transitions
SNAPSHOT_JPEG_QUALITY = 85  # JPEG quality for annotated frame snapshots

# Post-processing: temporal NMS windows (frames). Within each window only the
# highest-confidence detection of that class is kept (peak-confidence-wins).
NMS_WINDOW_FRAMES: dict = {
    "serve":   120,  # ~4s  — aligned with CLASS_COOLDOWN_OVERRIDES["serve"] to avoid cross-rally suppression
    "spike":    30,  # ~1s  — reduced from 45; best.pt has very low spike recall, avoid over-suppression
    "block":    45,  # ~1.5s
    "receive":  30,  # ~1s
    "set":      30,  # ~1s
}
# Confidence multipliers applied during post-processing
NO_PLAY_CONFIDENCE_PENALTY = 0.4   # Detections inside no-play segments
ORPHAN_SERVE_PENALTY = 0.35        # Serve detections outside any service segment
# Spike/block cannot physically occur during a service motion (server is airborne,
# receivers are waiting). Penalise hard enough to drop these below the 0.50 threshold.
SERVICE_CONTEXT_PENALTY = 0.45     # spike/block detected inside a service segment
SERVICE_CONTEXT_ACTIONS = frozenset({"spike", "block"})  # not: receive, set, serve

# Ball proximity gate (Layer 4 post-processing)
# Action detections without a ball detected nearby get penalised — helps suppress false positives
# where the model fires on player motion but the ball isn't in the area.
BALL_PROXIMITY_PENALTY = 0.5       # Confidence multiplier when no ball found nearby
BALL_PROXIMITY_FRAMES = 3          # Search ±N sampled frames (= ±9 actual frames at step=3)
BALL_PROXIMITY_DISTANCE = 500      # Max pixel distance to nearest ball centre
BALL_PROXIMITY_ACTIONS = frozenset({"spike", "block", "receive", "set"})  # Serve excluded
BALL_DETECTOR_CONF_THRESHOLD = 0.15  # Lower than default 0.25 — recover partially occluded/blurred balls in broadcast footage
COMPOUND_PENALTY_FLOOR = 0.22     # Prevent L1+L4 stacking from pushing confidence below this floor
                                   # (below ACTION_COUNT_MIN_CONFIDENCE so floored dets don't inflate stats)

# --- Adaptive Threshold Regulator ---
REGULATION_STEP = 0.05
MAX_REGULATED_THRESHOLD = 0.75
MAX_REGULATION_ITERATIONS = 3
MIN_REGULATION_CONFIDENCE = 0.50  # floor for per-class threshold
# Per-class cap on regulation iterations — protect low-count classes from over-regulation
MAX_REGULATION_ITERATIONS_OVERRIDE: dict = {
    "spike": 1,  # best.pt has ~1 spike/600 frames; cap at 1 step (max threshold 0.55) to avoid killing the only detection
}

RATE_CAPS = {
    "spike":   {"soft": 8.0,  "hard": 12.0},
    "block":   {"soft": 5.0,  "hard": 8.0},
    "receive": {"soft": 12.0, "hard": 18.0},
    "set":     {"soft": 8.0,  "hard": 12.0},
    "serve":   {"soft": 6.0,  "hard": 10.0},
}

RATIO_CHECKS = [
    # (numerator_class, denominator_class, expected_min, expected_max)
    ("spike",   "serve",  0.3, 3.0),
    ("receive", "serve",  0.5, 6.0),
    ("set",     "spike",  0.5, 3.0),
]

# --- Rule 0 — Segment sequence validation ---
# Logical game-rule corrections applied after filter_short_segments().
# These catch structural errors VideoMAE cannot resolve from raw pixels.
SEQ_MIN_PLAY_S = 0.5             # Play shorter than this flanked by no-play on both sides → flip to no-play
                                  # 0.5s = one VideoMAE window — only genuine single-frame flickers get caught
SEQ_SERVICE_ABSORB_NOPLAY_S = 3.0  # no-play immediately after service, this short → convert to play
SEQ_CONSECUTIVE_SERVICE_GAP_S = 2.0  # gap between two service segments this short → merge all into one service

# --- Rule 1 — Short segment filtering ---
SHORT_SEGMENT_THRESHOLD_S = 1.5        # Non-service segments shorter than this get merged

# --- Rule 2 — Speculative service insertion ---
SPECULATIVE_SERVICE_MIN_PLAY_S = 10.0  # Play segments longer than this with no preceding service
SPECULATIVE_SERVICE_LOOKBACK_S = 5.0   # Seconds to look back for an existing service
SPECULATIVE_SERVICE_DURATION_S = 2.0   # Width of the synthetic service window carved before the play
SPECULATIVE_SERVICE_CONFIDENCE = 0.4   # Initial confidence for synthetic segments
PROMOTED_SYNTHETIC_CONFIDENCE = 0.65   # Confidence after YOLO validation

# --- Skill level → detection confidence threshold ---
# Sportas UK 1-5 scale: higher level = cleaner technique = trust higher-conf detections
SKILL_LEVEL_CONF_THRESHOLD = {
    1: 0.18,
    2: 0.20,
    3: 0.25,
    4: 0.28,
    5: 0.32,
}

# --- Rule 3 — Sequence inference ---
INFERENCE_SET_MIN_CONF = 0.45          # Lowered from 0.60 — catch more set/block pairs
INFERENCE_BLOCK_MIN_CONF = 0.45        # Lowered from 0.60
INFERENCE_WINDOW_FRAMES = 60           # ~2s lookback (was 90 / 3s)
INFERENCE_SPIKE_CONF_BASE = 0.52
INFERENCE_SPIKE_CONF_BALL_BOOST = 0.06 # Added when ball visible near spike frame
INFERENCE_SPIKE_POSITION_RATIO = 0.4   # Spike at 40% of set->block distance
INFERENCE_BALL_SEARCH_FRAMES = 5       # +/-N sampled frames for ball visibility check

# R1: serve → receive gap
INFERENCE_SERVE_GAP_FRAMES = 90        # ~3s after serve, expect a receive
INFERENCE_RECEIVE_CONF_BASE = 0.48

# R3: set + spike → infer block (promote low-conf block detection)
INFERENCE_BLOCK_PROMO_MIN_CONF = 0.20  # Min block conf to promote near set+spike
INFERENCE_BLOCK_INFERRED_CONF = 0.45

# R4: spike → receive gap
INFERENCE_SPIKE_TO_RECEIVE_FRAMES = 90 # ~3s after spike, expect a receive if play continues

# R5: receive + spike gap → infer set
INFERENCE_RECEIVE_SPIKE_MIN_GAP = 60   # Min frames between receive and spike to infer set
INFERENCE_SET_INFERRED_CONF = 0.46


def compute_court_coordinates(
    video_path: str,
    ml_manager: MLManager,
    frame_detections: Dict[str, List[Dict]],
    game_segments: List[Dict],
) -> None:
    """
    Sample play/service frames to detect the court bounding rect, then write
    court_x and court_y (normalised 0–1) onto every detection dict that has a bbox.
    Mutates frame_detections in-place.

    court_x=0 → left edge, court_x=1 → right edge
    court_y=0 → top edge,  court_y=1 → bottom edge

    No-ops silently if the court detector is unavailable or if fewer than 3
    valid court bounding rects are sampled.
    """
    if ml_manager.court_detector is None:
        print("compute_court_coordinates: court detector not available — skipping")
        return

    active_ranges = [
        (seg["start_frame"], seg["end_frame"])
        for seg in game_segments
        if seg["game_state"] in ("play", "service")
    ]
    if not active_ranges:
        return

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return

    rects = []
    frame_num = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        frame_num += 1
        if frame_num % 60 != 0:
            continue
        if not any(s <= frame_num < e for s, e in active_ranges):
            continue
        try:
            detections = ml_manager.court_detector.segment_court(frame)
            mask = ml_manager.court_detector.get_court_mask(detections)
            if mask is None:
                continue
            mask_u8 = (mask > 0).astype(np.uint8) * 255
            pts = cv2.findNonZero(mask_u8)
            if pts is None:
                continue
            x, y, w, h = cv2.boundingRect(pts)
            rects.append((x, y, x + w, y + h))
        except Exception as e:
            print(f"compute_court_coordinates: error at frame {frame_num}: {e}")

    cap.release()

    if len(rects) < 3:
        print(f"compute_court_coordinates: only {len(rects)} valid samples — skipping")
        return

    rects_arr = np.array(rects, dtype=float)
    cx1 = float(np.median(rects_arr[:, 0]))
    cy1 = float(np.median(rects_arr[:, 1]))
    cx2 = float(np.median(rects_arr[:, 2]))
    cy2 = float(np.median(rects_arr[:, 3]))
    court_w = cx2 - cx1
    court_h = cy2 - cy1
    if court_w <= 0 or court_h <= 0:
        return

    print(f"compute_court_coordinates: court rect ({cx1:.0f},{cy1:.0f})→({cx2:.0f},{cy2:.0f}) from {len(rects)} samples")
    for frame_dets in frame_detections.values():
        for det in frame_dets:
            bbox = det.get("bbox")
            if bbox:
                center_x = (bbox["x1"] + bbox["x2"]) / 2
                center_y = (bbox["y1"] + bbox["y2"]) / 2
                det["court_x"] = max(0.0, min(1.0, (center_x - cx1) / court_w))
                det["court_y"] = max(0.0, min(1.0, (center_y - cy1) / court_h))
            else:
                det["court_x"] = None
                det["court_y"] = None


def group_rallies(
    game_segments: List[Dict],
    frame_detections: Dict[str, List[Dict]],
    fps: float,
) -> List[Dict]:
    """
    Group actions into rallies based on service segment boundaries.

    Each rally starts at the beginning of a service segment and ends one frame
    before the next service segment (or end of video for the last rally).

    Returns a list of rally dicts with action sequences and a heuristic winner field.
    """
    ACTION_CLASSES_SET = {"spike", "block", "set", "receive", "serve"}

    service_segments = sorted(
        [s for s in game_segments if s["game_state"] == "service"],
        key=lambda s: s["start_frame"],
    )
    if not service_segments:
        return []

    last_frame_overall = max((s["end_frame"] for s in game_segments), default=0)

    rally_boundaries = []
    for i, seg in enumerate(service_segments):
        rally_start = seg["start_frame"]
        if i + 1 < len(service_segments):
            rally_end = service_segments[i + 1]["start_frame"] - 1
        else:
            rally_end = last_frame_overall
        rally_boundaries.append((rally_start, rally_end))

    rallies = []
    for rally_index, (rally_start, rally_end) in enumerate(rally_boundaries):
        last_action_frame: dict = {}
        action_sequence = []

        sorted_frames = sorted(
            [(int(k), v) for k, v in frame_detections.items()
             if rally_start <= int(k) <= rally_end],
            key=lambda x: x[0],
        )
        for frame_num, dets in sorted_frames:
            for det in dets:
                class_name = det.get("class_name", "").lower()
                confidence = det.get("confidence", 0)
                if class_name not in ACTION_CLASSES_SET:
                    continue
                if confidence < ACTION_COUNT_MIN_CONFIDENCE:
                    continue
                cooldown = CLASS_COOLDOWN_OVERRIDES.get(class_name, ACTION_COOLDOWN_FRAMES)
                last_frame = last_action_frame.get(class_name, -cooldown - 1)
                if frame_num - last_frame > cooldown:
                    action_sequence.append({
                        "frame": frame_num,
                        "action": class_name,
                        "team": det.get("team"),
                    })
                    last_action_frame[class_name] = frame_num

        winner = None
        for event in reversed(action_sequence):
            if event["action"] in ("spike", "serve") and event["team"]:
                winner = event["team"]
                break

        timestamp_start = rally_start / fps
        timestamp_end = rally_end / fps
        rallies.append({
            "rally_index": rally_index,
            "start_frame": rally_start,
            "end_frame": rally_end,
            "timestamp_start": round(timestamp_start, 2),
            "timestamp_end": round(timestamp_end, 2),
            "duration_seconds": round(timestamp_end - timestamp_start, 2),
            "action_sequence": [e["action"] for e in action_sequence],
            "action_count": len(action_sequence),
            "winner": winner,
            "winner_confidence": "heuristic" if winner else None,
        })

    return rallies


def classify_game_segments(
    video_path: str,
    ml_manager: MLManager,
    total_frames: int,
    fps: float,
    progress_callback=None
) -> Tuple[List[Dict], int, int]:
    """
    Pass 1: Classify video into game state segments.

    Args:
        video_path: Path to video file
        ml_manager: Initialized MLManager instance
        total_frames: Total frames in video
        fps: Video frames per second
        progress_callback: Optional callback(progress_percent) for updates

    Returns:
        Tuple of (segments_list, play_frames_count, no_play_frames_count)
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Could not open video for classification: {video_path}")

    segments = []
    play_frames = 0
    no_play_frames = 0

    frame_buffer = []
    current_frame = 0
    segment_start = 0

    print(f"Pass 1: Classifying game segments ({total_frames} frames)...")

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_buffer.append(frame)
        current_frame += 1

        # When we have enough frames for a segment, classify it
        if len(frame_buffer) >= SEGMENT_FRAMES:
            try:
                # Classify this segment
                result = ml_manager.classify_game_state(frame_buffer)

                segment_end = segment_start + len(frame_buffer)
                timestamp_start = segment_start / fps
                timestamp_end = segment_end / fps

                segment_data = {
                    "start_frame": segment_start,
                    "end_frame": segment_end,
                    "timestamp_start": round(timestamp_start, 2),
                    "timestamp_end": round(timestamp_end, 2),
                    "game_state": result.predicted_class.value,
                    "confidence": round(result.confidence, 3)
                }
                segments.append(segment_data)

                # Count frames by state
                if result.predicted_class in (GameState.PLAY, GameState.SERVICE):
                    play_frames += len(frame_buffer)
                else:
                    no_play_frames += len(frame_buffer)

            except Exception as e:
                print(f"Error classifying segment at frame {segment_start}: {e}")
                # Default to play on error (safer to process)
                segments.append({
                    "start_frame": segment_start,
                    "end_frame": segment_start + len(frame_buffer),
                    "timestamp_start": round(segment_start / fps, 2),
                    "timestamp_end": round((segment_start + len(frame_buffer)) / fps, 2),
                    "game_state": "play",
                    "confidence": 0.0
                })
                play_frames += len(frame_buffer)

            # Slide the window (keep some overlap)
            segment_start += CLASSIFICATION_STEP
            frame_buffer = frame_buffer[CLASSIFICATION_STEP:]

            # Progress update
            if progress_callback:
                progress = int((current_frame / total_frames) * 30)  # Pass 1 is 0-30%
                progress_callback(progress)

    # Handle remaining frames
    if frame_buffer:
        # Pad to SEGMENT_FRAMES by repeating the last frame so VideoMAE always
        # receives its expected number of temporal patches (num_frames / tubelet_size).
        # Without this, a partial buffer of N < SEGMENT_FRAMES frames produces
        # N/2 temporal patches which mismatches the model's fixed position embedding.
        while len(frame_buffer) < SEGMENT_FRAMES:
            frame_buffer.append(frame_buffer[-1])
        try:
            result = ml_manager.classify_game_state(frame_buffer)
            segment_data = {
                "start_frame": segment_start,
                "end_frame": segment_start + len(frame_buffer),
                "timestamp_start": round(segment_start / fps, 2),
                "timestamp_end": round((segment_start + len(frame_buffer)) / fps, 2),
                "game_state": result.predicted_class.value,
                "confidence": round(result.confidence, 3)
            }
            segments.append(segment_data)

            if result.predicted_class in (GameState.PLAY, GameState.SERVICE):
                play_frames += len(frame_buffer)
            else:
                no_play_frames += len(frame_buffer)
        except Exception as e:
            print(f"Error classifying final segment: {e}")

    cap.release()

    # Resolve overlapping boundaries produced by the sliding window (window=48, stride=32
    # → 16-frame overlap between adjacent windows of different states).  Clip each segment
    # so it ends where the next one starts; discard any that become zero-duration.
    segments.sort(key=lambda s: s["start_frame"])
    for i in range(len(segments) - 1):
        if segments[i]["end_frame"] > segments[i + 1]["start_frame"]:
            segments[i]["end_frame"] = segments[i + 1]["start_frame"]
            segments[i]["timestamp_end"] = round(segments[i]["end_frame"] / fps, 2)
    segments = [s for s in segments if s["end_frame"] > s["start_frame"]]

    # Merge consecutive segments with same state
    merged_segments = merge_consecutive_segments(segments)

    print(f"Pass 1 complete: {len(merged_segments)} segments, {play_frames} play frames, {no_play_frames} no-play frames")

    return merged_segments, play_frames, no_play_frames


def merge_consecutive_segments(segments: List[Dict]) -> List[Dict]:
    """Merge consecutive segments with the same game state."""
    if not segments:
        return segments

    merged = [segments[0].copy()]

    for seg in segments[1:]:
        last = merged[-1]
        # Merge if same state and consecutive
        if seg["game_state"] == last["game_state"]:
            last["end_frame"] = seg["end_frame"]
            last["timestamp_end"] = seg["timestamp_end"]
            # Keep higher confidence
            if seg["confidence"] > last["confidence"]:
                last["confidence"] = seg["confidence"]
        else:
            merged.append(seg.copy())

    return merged


def filter_short_segments(
    segments: List[Dict],
    fps: float,
    threshold_s: float = SHORT_SEGMENT_THRESHOLD_S,
) -> Tuple[List[Dict], List[Dict]]:
    """
    Rule 1: Merge non-service segments shorter than threshold_s into their longer neighbor.
    Service segments are never touched.
    Returns (filtered_segments, merge_warnings).
    """
    if not segments:
        return segments, []

    # Work on a copy sorted by start_frame
    working = sorted([s.copy() for s in segments], key=lambda s: s["start_frame"])
    warnings: List[Dict] = []

    # Iterate until no more short segments remain (merging may create new adjacencies)
    changed = True
    while changed:
        changed = False
        new_working: List[Dict] = []

        i = 0
        while i < len(working):
            seg = working[i]

            # Service segments are never touched
            if seg["game_state"] == "service":
                new_working.append(seg)
                i += 1
                continue

            duration_s = (seg["end_frame"] - seg["start_frame"]) / fps
            if duration_s >= threshold_s:
                new_working.append(seg)
                i += 1
                continue

            # This segment is short — find neighbors
            left = new_working[-1] if new_working else None
            right = working[i + 1] if i + 1 < len(working) else None

            if left is None and right is None:
                # Single-segment list, skip
                new_working.append(seg)
                i += 1
                continue

            # Pick merge target: prefer a neighbor with the same game_state first,
            # then fall back to the longer neighbor.  This prevents short play segments
            # surrounded by long no-play blocks from being silently absorbed into no-play.
            left_len = (left["end_frame"] - left["start_frame"]) if left else -1
            right_len = (right["end_frame"] - right["start_frame"]) if right else -1

            left_same  = left  is not None and left["game_state"]  == seg["game_state"]
            right_same = right is not None and right["game_state"] == seg["game_state"]

            if left_same and (not right_same or left_len >= right_len):
                merge_left = True
            elif right_same:
                merge_left = False
            elif left is not None and (right is None or left_len >= right_len):
                merge_left = True
            else:
                merge_left = False

            if merge_left:
                # Merge into left neighbor (already in new_working)
                target = left
            else:
                # Merge into right neighbor (mutate in-place; it will be picked up at i+1)
                target = right

            # Never absorb a play segment into no-play — short play predictions from
            # VideoMAE represent real (if brief) rally activity that YOLO should process.
            # Keep isolated play segments rather than losing coverage entirely.
            if seg["game_state"] == "play" and target["game_state"] == "no-play":
                new_working.append(seg)
                i += 1
                continue

            if merge_left:
                target["end_frame"] = max(target["end_frame"], seg["end_frame"])
                target["timestamp_end"] = round(target["end_frame"] / fps, 2)
                target["confidence"] = max(target["confidence"], seg["confidence"])
            else:
                target["start_frame"] = min(target["start_frame"], seg["start_frame"])
                target["timestamp_start"] = round(target["start_frame"] / fps, 2)
                target["confidence"] = max(target["confidence"], seg["confidence"])

            warnings.append({
                "type": "short_segment_merged",
                "original_state": seg["game_state"],
                "merged_into_state": target["game_state"],
                "start_frame": seg["start_frame"],
                "end_frame": seg["end_frame"],
                "duration_s": round(duration_s, 2),
                "timestamp_start": seg.get("timestamp_start", round(seg["start_frame"] / fps, 2)),
                "timestamp_end": seg.get("timestamp_end", round(seg["end_frame"] / fps, 2)),
            })
            changed = True
            # Short segment is consumed — skip it, advance to next
            i += 1

        working = new_working

    # Final cleanup: merge consecutive same-state segments that may have been created
    working = merge_consecutive_segments(sorted(working, key=lambda s: s["start_frame"]))
    return working, warnings


def validate_segment_sequence(
    segments: List[Dict],
    fps: float,
    min_play_s: float = SEQ_MIN_PLAY_S,
    service_absorb_noplay_s: float = SEQ_SERVICE_ABSORB_NOPLAY_S,
    consecutive_service_gap_s: float = SEQ_CONSECUTIVE_SERVICE_GAP_S,
) -> Tuple[List[Dict], List[Dict]]:
    """
    Rule 0: Apply game-logic corrections to the segment sequence.

    VideoMAE sees raw pixels — it cannot know that a service must be followed by
    play, or that a 1-second "play" blip inside a dead-ball period is a flicker.
    This pass runs after filter_short_segments() and fixes four structural errors:

      Rule A — service → short no-play → play: the no-play is a boundary misclassification.
               Convert it to play so action detection covers the rally start.

      Rule B — play flicker: a play segment ≤ min_play_s flanked by no-play on both sides
               is almost certainly a VideoMAE flicker. Convert it to no-play.

      Rule C — consecutive services: two service segments separated by a gap ≤
               consecutive_service_gap_s (play or no-play) are one service phase.
               Merge the trio into a single service segment.

      Rule D — orphan terminal service: if the last segment (or the only remaining
               segment after the last play) is service with no play following, it is
               a false positive. Demote it to no-play.

    Returns (corrected_segments, warnings).
    """
    if not segments:
        return segments, []

    working = sorted([s.copy() for s in segments], key=lambda s: s["start_frame"])
    warnings: List[Dict] = []

    def _duration_s(seg: Dict) -> float:
        return (seg["end_frame"] - seg["start_frame"]) / fps

    def _warn(rule: str, seg: Dict, old_state: str, new_state: str) -> None:
        warnings.append({
            "type": "sequence_correction",
            "rule": rule,
            "original_state": old_state,
            "corrected_state": new_state,
            "start_frame": seg["start_frame"],
            "end_frame": seg["end_frame"],
            "timestamp_start": seg.get("timestamp_start", round(seg["start_frame"] / fps, 2)),
            "timestamp_end": seg.get("timestamp_end", round(seg["end_frame"] / fps, 2)),
            "duration_s": round(_duration_s(seg), 2),
        })

    # --- Rule C: merge consecutive service segments separated by a tiny gap ---
    changed = True
    while changed:
        changed = False
        new_w: List[Dict] = []
        i = 0
        while i < len(working):
            seg = working[i]
            # Look ahead: service ... tiny_gap ... service → merge all three
            if (
                seg["game_state"] == "service"
                and i + 2 < len(working)
                and working[i + 2]["game_state"] == "service"
                and _duration_s(working[i + 1]) <= consecutive_service_gap_s
            ):
                gap = working[i + 1]
                nxt = working[i + 2]
                merged = seg.copy()
                merged["end_frame"] = nxt["end_frame"]
                merged["timestamp_end"] = round(nxt["end_frame"] / fps, 2)
                merged["confidence"] = max(seg["confidence"], nxt["confidence"])
                _warn("C_consecutive_service", gap, gap["game_state"], "service")
                new_w.append(merged)
                i += 3
                changed = True
            else:
                new_w.append(seg)
                i += 1
        working = new_w

    # --- Rule A: service → short no-play → play: convert the no-play to play ---
    new_w = []
    i = 0
    while i < len(working):
        seg = working[i]
        if (
            seg["game_state"] == "service"
            and i + 1 < len(working)
            and working[i + 1]["game_state"] == "no-play"
            and _duration_s(working[i + 1]) <= service_absorb_noplay_s
            and i + 2 < len(working)
            and working[i + 2]["game_state"] == "play"
        ):
            gap = working[i + 1]
            old_state = gap["game_state"]
            gap["game_state"] = "play"
            gap["confidence"] = min(gap["confidence"], 0.5)  # mark as low-confidence correction
            _warn("A_service_noplay_boundary", gap, old_state, "play")
            new_w.append(seg)
            new_w.append(gap)
            i += 1  # gap will be re-appended at i+1 iteration above; skip re-processing
        else:
            new_w.append(seg)
        i += 1
    working = new_w

    # --- Rule B: play flicker — short play between two no-play regions → no-play ---
    new_w = []
    for i, seg in enumerate(working):
        if (
            seg["game_state"] == "play"
            and _duration_s(seg) <= min_play_s
            and i > 0 and working[i - 1]["game_state"] == "no-play"
            and i + 1 < len(working) and working[i + 1]["game_state"] == "no-play"
        ):
            old_state = seg["game_state"]
            seg = seg.copy()
            seg["game_state"] = "no-play"
            seg["confidence"] = min(seg["confidence"], 0.5)
            _warn("B_play_flicker", seg, old_state, "no-play")
        new_w.append(seg)
    working = new_w

    # --- Rule D: orphan terminal service — last segment is service with no play after → no-play ---
    has_play_after_last_service = False
    last_service_idx = -1
    for i, seg in enumerate(working):
        if seg["game_state"] == "service":
            last_service_idx = i
    if last_service_idx >= 0:
        has_play_after_last_service = any(
            s["game_state"] == "play" for s in working[last_service_idx + 1:]
        )
        if not has_play_after_last_service:
            seg = working[last_service_idx]
            old_state = seg["game_state"]
            working[last_service_idx] = seg.copy()
            working[last_service_idx]["game_state"] = "no-play"
            working[last_service_idx]["confidence"] = min(seg["confidence"], 0.5)
            _warn("D_orphan_terminal_service", working[last_service_idx], old_state, "no-play")

    # Final merge of any newly identical adjacent segments
    working = merge_consecutive_segments(sorted(working, key=lambda s: s["start_frame"]))
    return working, warnings


def insert_speculative_services(
    segments: List[Dict],
    fps: float,
    min_play_s: float = SPECULATIVE_SERVICE_MIN_PLAY_S,
    lookback_s: float = SPECULATIVE_SERVICE_LOOKBACK_S,
    service_duration_s: float = SPECULATIVE_SERVICE_DURATION_S,
) -> Tuple[List[Dict], List[Dict]]:
    """
    Rule 2 Stage A: For each play segment longer than min_play_s with no service
    segment ending within lookback_s of its start, carve a synthetic service segment
    immediately before it.
    Returns (updated_segments, speculative_info_list).
    """
    if not segments:
        return segments, []

    # Work on a copy sorted by start_frame
    working = sorted([s.copy() for s in segments], key=lambda s: s["start_frame"])
    speculative_info: List[Dict] = []

    insertions: List[Dict] = []
    for i, seg in enumerate(working):
        if seg["game_state"] != "play":
            continue

        play_start = seg["start_frame"]
        play_duration = (seg["end_frame"] - seg["start_frame"]) / fps
        if play_duration < min_play_s:
            continue

        # Look back: find any service segment ending within lookback_s of play_start
        lookback_frames = lookback_s * fps
        has_preceding_service = any(
            s["game_state"] == "service"
            and s["end_frame"] >= play_start - lookback_frames
            and s["end_frame"] <= play_start
            for s in working
        )
        if has_preceding_service:
            continue

        # Build synthetic window
        synth_end = play_start
        synth_start = max(0, play_start - int(service_duration_s * fps))
        synth_ts_start = round(synth_start / fps, 2)
        synth_ts_end = round(synth_end / fps, 2)

        # Find the segment immediately before this play and trim it
        for j in range(i - 1, -1, -1):
            prev = working[j]
            if prev["end_frame"] >= synth_start and prev["game_state"] != "service":
                prev["end_frame"] = synth_start
                prev["timestamp_end"] = round(synth_start / fps, 2)
                break

        # Create synthetic segment
        synthetic_seg = {
            "game_state": "service",
            "start_frame": synth_start,
            "end_frame": synth_end,
            "timestamp_start": synth_ts_start,
            "timestamp_end": synth_ts_end,
            "confidence": SPECULATIVE_SERVICE_CONFIDENCE,
            "synthetic": True,
            "source": "speculative_pre_pass2",
        }
        insertions.append(synthetic_seg)

        speculative_info.append({
            "type": "speculative_service_inserted",
            "start_frame": synth_start,
            "end_frame": synth_end,
            "timestamp_start": synth_ts_start,
            "timestamp_end": synth_ts_end,
            "preceding_play_start_frame": play_start,
        })

    # Add insertions and re-sort
    working.extend(insertions)
    working.sort(key=lambda s: s["start_frame"])

    # Remove zero-duration segments created by trimming
    working = [s for s in working if s["end_frame"] > s["start_frame"]]

    return working, speculative_info


def get_segment_at_frame(segments: List[Dict], frame_num: int) -> Dict:
    """
    Find which segment a frame belongs to.

    When segments overlap (due to sliding window), prefer play/service over no-play
    to avoid missing potential actions.
    """
    matching_segments = []
    for seg in segments:
        if seg["start_frame"] <= frame_num < seg["end_frame"]:
            matching_segments.append(seg)

    if not matching_segments:
        # Default to play if no segment found
        return {"game_state": "play", "confidence": 0.0}

    if len(matching_segments) == 1:
        return matching_segments[0]

    # Multiple overlapping segments - prefer play/service over no-play
    # Priority: service > play > no-play (to maximize action detection)
    for state in ["service", "play", "no-play"]:
        for seg in matching_segments:
            if seg["game_state"] == state:
                return seg

    return matching_segments[0]


def compute_processable_ranges(segments: List[Dict], total_frames: int) -> List[Tuple[int, int]]:
    """
    Compute frame ranges that should be processed based on game state classification.

    Skips high-confidence no-play segments but adds buffer zones around
    play/service boundaries to avoid missing rally starts/ends.

    Returns:
        Sorted list of (start_frame, end_frame) tuples to process.
    """
    if not segments:
        return [(0, total_frames)]

    # Collect segments that should be processed
    processable = []
    for seg in segments:
        if seg["game_state"] != "no-play":
            # Always process play/service segments
            processable.append((seg["start_frame"], seg["end_frame"]))
        elif seg["confidence"] <= SKIP_CONFIDENCE_THRESHOLD:
            # Low-confidence no-play — process anyway (model isn't sure)
            processable.append((seg["start_frame"], seg["end_frame"]))

    if not processable:
        # All segments are high-confidence no-play — process everything as fallback
        return [(0, total_frames)]

    # Expand each range by buffer on both sides
    buffered = []
    for start, end in processable:
        buffered.append((
            max(0, start - BOUNDARY_BUFFER_FRAMES),
            min(total_frames, end + BOUNDARY_BUFFER_FRAMES)
        ))

    # Merge overlapping ranges
    buffered.sort()
    merged = [buffered[0]]
    for start, end in buffered[1:]:
        if start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    return merged


def is_in_processable_range(frame_num: int, ranges: List[Tuple[int, int]]) -> bool:
    """Check if a frame number falls within any processable range."""
    for start, end in ranges:
        if start <= frame_num < end:
            return True
        if frame_num < start:
            return False  # Ranges are sorted, no need to check further
    return False


def cross_validate_service(
    game_segments: List[Dict],
    frame_detections: Dict[str, Any],
    fps: float
) -> List[Dict]:
    """
    Cross-validate VideoMAE service segments with YOLO serve detections.

    Returns list of validation flags:
    - service_confirmed: Service segment has matching YOLO serve detection
    - service_no_serve: Service segment with NO YOLO serve (possibly misclassified)
    - serve_no_service: YOLO serve detected outside any service segment
    """
    flags = []

    # 1. For each service segment, check for YOLO serve detections in range
    for seg in game_segments:
        if seg["game_state"] != "service":
            continue

        has_serve = False
        for frame_str, dets in frame_detections.items():
            frame_num = int(frame_str)
            if seg["start_frame"] <= frame_num < seg["end_frame"]:
                if any(d.get("class_name", "").lower() == "serve" for d in dets):
                    has_serve = True
                    break

        flags.append({
            "type": "service_confirmed" if has_serve else "service_no_serve",
            "segment_start_frame": seg["start_frame"],
            "segment_end_frame": seg["end_frame"],
            "timestamp_start": seg["timestamp_start"],
            "timestamp_end": seg["timestamp_end"],
            "confidence": seg["confidence"],
        })

    # 2. For each YOLO serve detection, check if it falls inside a service segment
    for frame_str, dets in frame_detections.items():
        frame_num = int(frame_str)
        for det in dets:
            if det.get("class_name", "").lower() != "serve":
                continue
            in_service = any(
                seg["game_state"] == "service"
                and seg["start_frame"] <= frame_num < seg["end_frame"]
                for seg in game_segments
            )
            if not in_service:
                flags.append({
                    "type": "serve_no_service",
                    "frame": frame_num,
                    "timestamp": round(frame_num / fps, 2),
                    "confidence": det.get("confidence", 0),
                })

    return flags


def promote_or_demote_synthetics(
    segments: List[Dict],
    cross_val_flags: List[Dict],
    fps: float,
) -> Tuple[List[Dict], List[Dict], List[Dict]]:
    """
    Rule 2 Stage B: After cross-validation, validate synthetic service segments.
    - service_confirmed for a synthetic -> promote (raise confidence, clear synthetic flag)
    - service_no_serve for a synthetic -> demote (remove from segments, add inference_warning)
    Also: for each serve_no_service flag not already covered by a service segment,
    create a post-hoc synthetic service segment (for rally grouping only).
    Returns (updated_segments, updated_cross_val_flags, inference_warnings).
    """
    working = [s.copy() for s in segments]
    flags = [f.copy() for f in cross_val_flags]
    inference_warnings: List[Dict] = []

    # Identify synthetic segments
    synthetics = [s for s in working if s.get("synthetic") is True]

    segments_to_remove: List[Dict] = []
    for synth in synthetics:
        # Find matching cross_val_flag by start/end frame
        matched_flag = None
        for flag in flags:
            if (flag.get("type") in ("service_confirmed", "service_no_serve")
                    and flag.get("segment_start_frame") == synth["start_frame"]
                    and flag.get("segment_end_frame") == synth["end_frame"]):
                matched_flag = flag
                break

        if matched_flag is None:
            continue

        if matched_flag["type"] == "service_confirmed":
            # Promote: raise confidence, clear synthetic flag
            synth["confidence"] = PROMOTED_SYNTHETIC_CONFIDENCE
            synth["source"] = "validated_synthetic"
            synth.pop("synthetic", None)
        elif matched_flag["type"] == "service_no_serve":
            # Demote: mark for removal
            segments_to_remove.append(synth)
            inference_warnings.append({
                "type": "speculative_service_rejected",
                "timestamp_start": synth.get("timestamp_start"),
                "timestamp_end": synth.get("timestamp_end"),
                "start_frame": synth["start_frame"],
                "end_frame": synth["end_frame"],
                "reason": "no_yolo_serve_found",
            })

    # Remove demoted segments
    for seg in segments_to_remove:
        working = [s for s in working if not (
            s["start_frame"] == seg["start_frame"]
            and s["end_frame"] == seg["end_frame"]
            and s.get("synthetic") is True
        )]

    # Post-hoc synthetic creation from orphan serves
    for flag in flags:
        if flag.get("type") != "serve_no_service":
            continue

        frame = flag["frame"]

        # Check if the orphan serve frame is already within any remaining service segment
        in_service = any(
            s["game_state"] == "service"
            and s["start_frame"] <= frame < s["end_frame"]
            for s in working
        )
        if in_service:
            continue

        # Create post-hoc synthetic centered around the orphan serve
        half_dur = int(SPECULATIVE_SERVICE_DURATION_S * fps / 2)
        ph_start = max(0, frame - half_dur)
        ph_end = frame + half_dur
        ph_ts_start = round(ph_start / fps, 2)
        ph_ts_end = round(ph_end / fps, 2)

        # Trim any non-service neighbor segments that overlap this new window
        for s in working:
            if s["game_state"] == "service":
                continue
            # Overlaps on the right side of existing segment
            if s["start_frame"] < ph_start and s["end_frame"] > ph_start and s["end_frame"] <= ph_end:
                s["end_frame"] = ph_start
                s["timestamp_end"] = round(ph_start / fps, 2)
            # Overlaps on the left side of existing segment
            elif s["start_frame"] >= ph_start and s["start_frame"] < ph_end and s["end_frame"] > ph_end:
                s["start_frame"] = ph_end
                s["timestamp_start"] = round(ph_end / fps, 2)
            # Fully contained — will be handled by zero-duration filter
            elif s["start_frame"] >= ph_start and s["end_frame"] <= ph_end:
                s["end_frame"] = s["start_frame"]  # zero-duration, will be filtered

        post_hoc_seg = {
            "game_state": "service",
            "start_frame": ph_start,
            "end_frame": ph_end,
            "timestamp_start": ph_ts_start,
            "timestamp_end": ph_ts_end,
            "synthetic": True,
            "source": "post_hoc_serve_evidence",
            "confidence": 0.60,
        }
        working.append(post_hoc_seg)

        inference_warnings.append({
            "type": "post_hoc_service_inserted",
            "source_serve_frame": frame,
            "timestamp": round(frame / fps, 2),
            "confidence": 0.60,
        })

    # Remove zero-duration segments
    working = [s for s in working if s["end_frame"] > s["start_frame"]]

    # Re-sort and merge consecutive same-state segments
    working.sort(key=lambda s: s["start_frame"])
    working = merge_consecutive_segments(working)

    return working, flags, inference_warnings


def apply_inference_rules(
    frame_detections: Dict,
    game_segments: List[Dict],
    rallies: List[Dict],
    fps: float,
) -> List[Dict]:
    """
    Rule 3: Sequence inference — infers missing actions from volleyball rally logic.

    Only real (non-inferred) detections are used as anchors; inferred events are
    never chained into further rules to prevent phantom sequence fabrication.
    Every inferred timestamp is fact-checked against VideoMAE play segments.

    Rules applied per rally:
      R2 (original): set→block gap, no spike → infer spike
      R1: serve, no receive within 3s → infer receive
      R3: set+high-conf spike, low-conf block detected nearby → infer block
      R4: spike, play continues >2s, no receive → infer receive
      R5: receive→spike gap >2s, no set between → infer set

    Returns list of inferred event dicts (do NOT add to frame_detections or action_counts).
    """
    import bisect

    # ── Helpers ─────────────────────────────────────────────────────────────

    def _in_play_segment(frame: int) -> bool:
        for seg in game_segments:
            if seg.get("game_state") == "play" and seg["start_frame"] <= frame <= seg["end_frame"]:
                return True
        return False

    def _check_ball_visible(target_frame: int) -> bool:
        idx = frame_to_idx.get(target_frame)
        if idx is None:
            pos = bisect.bisect_left(sampled_frames_sorted, target_frame)
            idx = min(pos, len(sampled_frames_sorted) - 1) if sampled_frames_sorted else None
        if idx is None:
            return False
        for offset in range(-INFERENCE_BALL_SEARCH_FRAMES, INFERENCE_BALL_SEARCH_FRAMES + 1):
            ni = idx + offset
            if 0 <= ni < len(sampled_frames_sorted):
                if sampled_frames_sorted[ni] in ball_centers:
                    return True
        return False

    # ── Build ball_centers ───────────────────────────────────────────────────
    ball_centers: Dict[int, List[Tuple[float, float]]] = {}
    for frame_str, dets in frame_detections.items():
        fnum = int(frame_str)
        centers = []
        for d in dets:
            if d.get("class_name", "").lower() == "ball":
                b = d.get("bbox", {})
                cx = (b.get("x1", 0) + b.get("x2", 0)) / 2
                cy = (b.get("y1", 0) + b.get("y2", 0)) / 2
                centers.append((cx, cy))
        if centers:
            ball_centers[fnum] = centers

    sampled_frames_sorted: List[int] = sorted(int(k) for k in frame_detections.keys())
    frame_to_idx: Dict[int, int] = {f: i for i, f in enumerate(sampled_frames_sorted)}

    inferred_events: List[Dict] = []

    for rally in sorted(rallies, key=lambda r: r["start_frame"]):
        rally_start = rally["start_frame"]
        rally_end = rally["end_frame"]
        rally_idx = rally.get("rally_index")

        # Collect REAL detections only — skip inferred to prevent chaining
        serve_events:   List[Tuple[int, float]] = []
        set_events:     List[Tuple[int, float]] = []
        block_all:      List[Tuple[int, float]] = []   # all confidence levels
        block_high:     List[Tuple[int, float]] = []   # above INFERENCE_BLOCK_MIN_CONF
        spike_events:   List[Tuple[int, float]] = []
        spike_frames:   set = set()
        receive_events: List[Tuple[int, float]] = []
        receive_frames: set = set()

        for frame_str, dets in frame_detections.items():
            fnum = int(frame_str)
            if not (rally_start <= fnum <= rally_end):
                continue
            for det in dets:
                if det.get("inferred", False):
                    continue
                cls  = det.get("class_name", "").lower()
                conf = det.get("confidence", 0.0)
                if cls == "serve":
                    serve_events.append((fnum, conf))
                elif cls == "set" and conf > INFERENCE_SET_MIN_CONF:
                    set_events.append((fnum, conf))
                elif cls == "block":
                    block_all.append((fnum, conf))
                    if conf > INFERENCE_BLOCK_MIN_CONF:
                        block_high.append((fnum, conf))
                elif cls == "spike":
                    spike_events.append((fnum, conf))
                    spike_frames.add(fnum)
                elif cls == "receive":
                    receive_events.append((fnum, conf))
                    receive_frames.add(fnum)

        # ── R2: set→block gap, no spike → infer spike ───────────────────────
        for block_frame, block_conf in block_high:
            window_start = max(block_frame - INFERENCE_WINDOW_FRAMES, rally_start)
            candidates = [(f, c) for f, c in set_events if window_start <= f < block_frame]
            if not candidates:
                continue
            set_frame, set_conf = max(candidates, key=lambda x: x[1])
            if any(sf for sf in spike_frames if set_frame <= sf <= block_frame):
                continue
            spike_frame = set_frame + round(INFERENCE_SPIKE_POSITION_RATIO * (block_frame - set_frame))
            if not _in_play_segment(spike_frame):
                continue
            ball_visible = _check_ball_visible(spike_frame)
            conf = INFERENCE_SPIKE_CONF_BASE + (INFERENCE_SPIKE_CONF_BALL_BOOST if ball_visible else 0.0)
            inferred_events.append({
                "type": "inferred_spike_set_block_gap",
                "class_name": "spike",
                "confidence": round(conf, 3),
                "inferred": True,
                "inference_rule": "set_block_gap",
                "frame": spike_frame,
                "timestamp": round(spike_frame / fps, 2),
                "bbox": None,
                "set_frame": set_frame,
                "block_frame": block_frame,
                "set_confidence": round(set_conf, 3),
                "block_confidence": round(block_conf, 3),
                "ball_visible_in_window": ball_visible,
                "rally_index": rally_idx,
            })

        # ── R1: serve → no receive within window → infer receive ────────────
        for serve_frame, serve_conf in serve_events:
            window_end = min(serve_frame + INFERENCE_SERVE_GAP_FRAMES, rally_end)
            if any(rf for rf in receive_frames if serve_frame < rf <= window_end):
                continue
            receive_frame = serve_frame + round(fps * 1.5)
            if receive_frame > rally_end:
                continue
            if not _in_play_segment(receive_frame):
                continue
            inferred_events.append({
                "type": "inferred_receive_after_serve",
                "class_name": "receive",
                "confidence": INFERENCE_RECEIVE_CONF_BASE,
                "inferred": True,
                "inference_rule": "serve_receive_gap",
                "frame": receive_frame,
                "timestamp": round(receive_frame / fps, 2),
                "bbox": None,
                "anchor_frame": serve_frame,
                "anchor_confidence": round(serve_conf, 3),
                "rally_index": rally_idx,
            })

        # ── R3: set + high-conf spike + low-conf block nearby → infer block ─
        for spike_frame, spike_conf in spike_events:
            if spike_conf < 0.60:
                continue
            window_start = max(spike_frame - INFERENCE_WINDOW_FRAMES, rally_start)
            if not any(f for f, _ in set_events if window_start <= f < spike_frame):
                continue
            # Low-conf block near the spike (not already above threshold)
            candidates = [
                (f, c) for f, c in block_all
                if spike_frame - 30 <= f <= spike_frame + 60
                and INFERENCE_BLOCK_PROMO_MIN_CONF <= c < INFERENCE_BLOCK_MIN_CONF
            ]
            if not candidates:
                continue
            block_frame, orig_conf = max(candidates, key=lambda x: x[1])
            if not _in_play_segment(block_frame):
                continue
            inferred_events.append({
                "type": "inferred_block_set_spike",
                "class_name": "block",
                "confidence": INFERENCE_BLOCK_INFERRED_CONF,
                "inferred": True,
                "inference_rule": "set_spike_block_promo",
                "frame": block_frame,
                "timestamp": round(block_frame / fps, 2),
                "bbox": None,
                "anchor_spike_frame": spike_frame,
                "anchor_spike_confidence": round(spike_conf, 3),
                "original_block_confidence": round(orig_conf, 3),
                "rally_index": rally_idx,
            })

        # ── R4: spike → play continues >2s, no receive → infer receive ──────
        for spike_frame, spike_conf in spike_events:
            if rally_end - spike_frame < 2 * fps:
                continue
            window_end = min(spike_frame + INFERENCE_SPIKE_TO_RECEIVE_FRAMES, rally_end)
            if any(rf for rf in receive_frames if spike_frame < rf <= window_end):
                continue
            # Skip if a new serve happens before the expected receive
            if any(sf for sf, _ in serve_events if spike_frame < sf <= window_end):
                continue
            receive_frame = spike_frame + round(fps * 1.0)
            if receive_frame > rally_end:
                continue
            if not _in_play_segment(receive_frame):
                continue
            inferred_events.append({
                "type": "inferred_receive_after_spike",
                "class_name": "receive",
                "confidence": INFERENCE_RECEIVE_CONF_BASE,
                "inferred": True,
                "inference_rule": "spike_receive_gap",
                "frame": receive_frame,
                "timestamp": round(receive_frame / fps, 2),
                "bbox": None,
                "anchor_frame": spike_frame,
                "anchor_confidence": round(spike_conf, 3),
                "rally_index": rally_idx,
            })

        # ── R5: receive→spike, gap >2s, no set between → infer set ──────────
        for receive_frame, receive_conf in receive_events:
            for spike_frame, spike_conf in spike_events:
                gap = spike_frame - receive_frame
                if gap < INFERENCE_RECEIVE_SPIKE_MIN_GAP:
                    continue
                if gap > INFERENCE_WINDOW_FRAMES * 2:
                    continue  # too far — likely different rallies
                if any(f for f, _ in set_events if receive_frame < f < spike_frame):
                    continue
                set_frame = receive_frame + round(0.4 * gap)
                if not _in_play_segment(set_frame):
                    continue
                inferred_events.append({
                    "type": "inferred_set_receive_spike_gap",
                    "class_name": "set",
                    "confidence": INFERENCE_SET_INFERRED_CONF,
                    "inferred": True,
                    "inference_rule": "receive_spike_gap",
                    "frame": set_frame,
                    "timestamp": round(set_frame / fps, 2),
                    "bbox": None,
                    "anchor_receive_frame": receive_frame,
                    "anchor_spike_frame": spike_frame,
                    "rally_index": rally_idx,
                })

    return inferred_events


def post_process_detections(
    frame_detections: dict,
    game_segments: list,
    cross_val_flags: list,
) -> tuple:
    """
    Three-layer post-processing pass that runs after Pass 2 and cross-validation.

    Layer 1 - Context penalty:
        Detections in no-play segments get confidence * NO_PLAY_CONFIDENCE_PENALTY.
        Orphan serve detections get confidence * ORPHAN_SERVE_PENALTY (heavy).

    Layer 2 - Temporal NMS (per action class):
        Within each NMS_WINDOW_FRAMES window, only the peak-confidence detection is
        kept. Algorithm: greedy confidence-descending — accept best detection first,
        then suppress all same-class detections within +/-window frames.

    Layer 3 - Per-frame burst filter:
        If a single frame has >3 different action classes, keep only the top-3 by
        confidence (guards against multi-class hallucinations on ambiguous frames).

    Returns:
        (clean_frame_detections, recomputed_action_counts)
    """
    from collections import defaultdict

    ACTION_CLASSES_SET = {"spike", "block", "set", "receive", "serve"}

    # --- Layer 1: Context penalty ---

    # Build set of no-play frame numbers for fast lookup
    no_play_frames: set = set()
    service_frames: set = set()
    for seg in game_segments:
        if seg["game_state"] == "no-play":
            for f in range(seg["start_frame"], seg["end_frame"] + 1):
                no_play_frames.add(f)
        elif seg["game_state"] == "service":
            for f in range(seg["start_frame"], seg["end_frame"] + 1):
                service_frames.add(f)

    # Build set of orphan serve frame numbers from cross-validation flags
    orphan_serve_frames: set = set()
    for flag in cross_val_flags:
        if flag["type"] == "serve_no_service":
            orphan_serve_frames.add(flag["frame"])

    # Apply penalties on shallow copies — never mutate the original dicts
    penalized: dict = {}
    for frame_str, dets in frame_detections.items():
        frame_num = int(frame_str)
        new_dets = []
        for det in dets:
            det = dict(det)  # shallow copy
            class_name = det.get("class_name", "").lower()
            if frame_num in no_play_frames:
                det["confidence"] = det["confidence"] * NO_PLAY_CONFIDENCE_PENALTY
                det["post_processed"] = "no_play_penalty"
            elif class_name == "serve" and frame_num in orphan_serve_frames:
                det["confidence"] = det["confidence"] * ORPHAN_SERVE_PENALTY
                det["post_processed"] = "orphan_serve_penalty"
            elif class_name in SERVICE_CONTEXT_ACTIONS and frame_num in service_frames:
                # Spike/block cannot happen while the server is executing a serve.
                # Penalise hard enough that these fall below ACTION_COUNT_MIN_CONFIDENCE.
                det["confidence"] = det["confidence"] * SERVICE_CONTEXT_PENALTY
                det["post_processed"] = "service_context_penalty"
            new_dets.append(det)
        penalized[frame_str] = new_dets

    # --- Layer 2: Temporal NMS per action class ---

    # Collect all (frame_num, det) per class
    class_candidates: dict = defaultdict(list)
    for frame_str, dets in penalized.items():
        frame_num = int(frame_str)
        for det in dets:
            cn = det.get("class_name", "").lower()
            if cn in ACTION_CLASSES_SET:
                class_candidates[cn].append((frame_num, det))

    # Greedy confidence-descending NMS: accept best first, suppress window around it
    suppressed: set = set()  # set of (frame_num, class_name) to drop
    for class_name, candidates in class_candidates.items():
        window = NMS_WINDOW_FRAMES.get(class_name, ACTION_COOLDOWN_FRAMES)
        candidates.sort(key=lambda x: -x[1]["confidence"])  # best confidence first
        accepted_frames: list = []
        for frame_num, det in candidates:
            if any(abs(frame_num - a) <= window for a in accepted_frames):
                suppressed.add((frame_num, class_name))
            else:
                accepted_frames.append(frame_num)

    # Rebuild detections without suppressed entries
    after_nms: dict = {}
    for frame_str, dets in penalized.items():
        frame_num = int(frame_str)
        kept = [
            d for d in dets
            if (frame_num, d.get("class_name", "").lower()) not in suppressed
        ]
        if kept:
            after_nms[frame_str] = kept

    # --- Layer 3: Per-frame burst filter ---
    after_burst: dict = {}
    MAX_ACTIONS_PER_FRAME = 3
    for frame_str, dets in after_nms.items():
        action_dets = [d for d in dets if d.get("class_name", "").lower() in ACTION_CLASSES_SET]
        other_dets  = [d for d in dets if d.get("class_name", "").lower() not in ACTION_CLASSES_SET]
        unique_classes = {d.get("class_name", "").lower() for d in action_dets}
        if len(unique_classes) > MAX_ACTIONS_PER_FRAME:
            action_dets.sort(key=lambda d: -d["confidence"])
            action_dets = action_dets[:MAX_ACTIONS_PER_FRAME]
        kept = other_dets + action_dets
        if kept:
            after_burst[frame_str] = kept

    # --- Layer 4: Ball proximity gate ---
    # Actions in BALL_PROXIMITY_ACTIONS (spike/block/receive/set) are penalised ONLY
    # when a ball IS visible somewhere in the ±BALL_PROXIMITY_FRAMES window but NOT
    # near this action (suggesting the model fired on a player gesture, not a real
    # action).  If no ball is detected in the window at all (fast-moving / occluded),
    # the penalty is skipped — we don't want to punish valid detections just because
    # the ball happened to be undetectable.  Serves are always excluded.
    #
    # ball_centers is built from the raw frame_detections input (before any filtering
    # layers) so ball detections that were removed by earlier layers are still used
    # for proximity lookups.

    # Build per-frame ball centre map from raw (pre-filtered) detections
    ball_centers: dict[int, list[tuple[float, float]]] = {}
    for frame_str, dets in frame_detections.items():
        fnum = int(frame_str)
        centers = []
        for d in dets:
            if d.get("class_name", "").lower() == "ball":
                b = d.get("bbox", {})
                cx = (b.get("x1", 0) + b.get("x2", 0)) / 2
                cy = (b.get("y1", 0) + b.get("y2", 0)) / 2
                centers.append((cx, cy))
        if centers:
            ball_centers[fnum] = centers

    # Index sampled frames so we can look up neighbours by position
    sampled_frames_sorted = sorted(after_burst.keys(), key=int)
    frame_index: dict[int, int] = {int(f): i for i, f in enumerate(sampled_frames_sorted)}

    clean: dict = {}
    for frame_str, dets in after_burst.items():
        fnum = int(frame_str)
        idx = frame_index.get(fnum, -1)
        new_dets = []
        for det in dets:
            det = dict(det)
            cn = det.get("class_name", "").lower()
            if cn in BALL_PROXIMITY_ACTIONS:
                b = det.get("bbox", {})
                act_cx = (b.get("x1", 0) + b.get("x2", 0)) / 2
                act_cy = (b.get("y1", 0) + b.get("y2", 0)) / 2
                found_ball = False
                if idx >= 0:
                    for offset in range(-BALL_PROXIMITY_FRAMES, BALL_PROXIMITY_FRAMES + 1):
                        ni = idx + offset
                        if 0 <= ni < len(sampled_frames_sorted):
                            nfnum = int(sampled_frames_sorted[ni])
                            for bx, by in ball_centers.get(nfnum, []):
                                dist = ((act_cx - bx) ** 2 + (act_cy - by) ** 2) ** 0.5
                                if dist < BALL_PROXIMITY_DISTANCE:
                                    found_ball = True
                                    break
                        if found_ball:
                            break
                if not found_ball:
                    # Only penalise when the ball IS visible somewhere in the search
                    # window but is not near this action.  If no ball is detected in
                    # the window at all, skip the penalty (ball may simply be occluded
                    # or moving too fast for the detector to pick up).
                    has_any_ball_in_window = False
                    if idx >= 0:
                        for offset in range(-BALL_PROXIMITY_FRAMES, BALL_PROXIMITY_FRAMES + 1):
                            ni = idx + offset
                            if 0 <= ni < len(sampled_frames_sorted) and ball_centers.get(int(sampled_frames_sorted[ni])):
                                has_any_ball_in_window = True
                                break
                    if has_any_ball_in_window:
                        det["confidence"] = det["confidence"] * BALL_PROXIMITY_PENALTY
                        existing = det.get("post_processed", "")
                        det["post_processed"] = (
                            existing + "+ball_proximity_penalty" if existing else "ball_proximity_penalty"
                        )
            new_dets.append(det)
        if new_dets:
            clean[frame_str] = new_dets

    # --- Compound penalty floor ---
    # Prevent L1+L4 stacking from making detections completely invisible.
    # Floor is below ACTION_COUNT_MIN_CONFIDENCE so these dets don't inflate counts —
    # they are preserved in detections_json for debugging and inference rule inspection.
    for frame_str, dets in clean.items():
        for det in dets:
            if det.get("post_processed") and det["confidence"] < COMPOUND_PENALTY_FLOOR:
                det["confidence"] = COMPOUND_PENALTY_FLOOR
                det["post_processed"] = det["post_processed"] + "+floor_applied"

    # --- Recompute action_counts from cleaned detections ---
    action_counts: dict = defaultdict(int)
    last_action_frame_pp: dict = {}
    for frame_str in sorted(clean.keys(), key=int):
        frame_num = int(frame_str)
        for det in clean[frame_str]:
            cn = det.get("class_name", "").lower()
            if cn not in ACTION_CLASSES_SET:
                continue
            if det["confidence"] < ACTION_COUNT_MIN_CONFIDENCE:
                continue
            cooldown = CLASS_COOLDOWN_OVERRIDES.get(cn, ACTION_COOLDOWN_FRAMES)
            last = last_action_frame_pp.get(cn, -cooldown - 1)
            if frame_num - last > cooldown:
                action_counts[cn] += 1
                last_action_frame_pp[cn] = frame_num

    return clean, dict(action_counts)


def _count_with_threshold(frame_detections: dict, per_class_thresholds: dict, play_seconds: float) -> dict:
    """Re-count action detections using per-class confidence thresholds. Returns {class: count}."""
    counts = {}
    for frame_data in frame_detections.values():
        for det in frame_data if isinstance(frame_data, list) else frame_data.get("detections", []):
            cls = det.get("class_name")
            if cls == "ball":
                continue
            threshold = per_class_thresholds.get(cls, MIN_REGULATION_CONFIDENCE)
            if det.get("confidence", 0) >= threshold:
                counts[cls] = counts.get(cls, 0) + 1
    return counts


def apply_adaptive_thresholds(
    frame_detections: dict,
    action_counts: dict,
    play_seconds: float
) -> tuple:
    """
    Detect implausible action ratios/rates and raise per-class confidence
    thresholds to bring counts into plausible volleyball range.

    Returns (regulated_counts, regulation_report).
    regulation_report is empty dict if no regulation was applied.
    """
    if play_seconds <= 0:
        return action_counts, {}

    play_minutes = play_seconds / 60.0
    regulation_report = {}
    per_class_thresholds = {}  # only populated for regulated classes

    # Identify over-detected classes
    over_detected = set()
    triggers = {}

    for cls, caps in RATE_CAPS.items():
        count = action_counts.get(cls, 0)
        rate = count / play_minutes if play_minutes > 0 else 0
        if rate > caps["hard"]:
            over_detected.add(cls)
            triggers[cls] = "rate_cap"

    for num_cls, den_cls, ratio_min, ratio_max in RATIO_CHECKS:
        num = action_counts.get(num_cls, 0)
        den = action_counts.get(den_cls, 0)
        if den == 0:
            continue
        ratio = num / den
        if ratio < ratio_min or ratio > ratio_max:
            # The over-represented class is the numerator if ratio > max, denominator if ratio < min
            if ratio > ratio_max:
                over_detected.add(num_cls)
                if num_cls not in triggers:
                    triggers[num_cls] = "ratio_check"
            elif ratio < ratio_min and den > num:
                over_detected.add(den_cls)
                if den_cls not in triggers:
                    triggers[den_cls] = "ratio_check"

    if not over_detected:
        return action_counts, {}

    # Initialize thresholds for all classes
    current_thresholds = {cls: MIN_REGULATION_CONFIDENCE for cls in RATE_CAPS}
    original_counts = dict(action_counts)
    current_counts = dict(action_counts)

    # Iteratively raise thresholds for over-detected classes
    for cls in over_detected:
        original_count = original_counts.get(cls, 0)
        current_threshold = MIN_REGULATION_CONFIDENCE

        max_iters = MAX_REGULATION_ITERATIONS_OVERRIDE.get(cls, MAX_REGULATION_ITERATIONS)
        for _ in range(max_iters):
            current_threshold = min(
                current_threshold + REGULATION_STEP,
                MAX_REGULATED_THRESHOLD
            )
            current_thresholds[cls] = current_threshold
            new_counts = _count_with_threshold(frame_detections, current_thresholds, play_seconds)
            new_count = new_counts.get(cls, 0)
            new_rate = new_count / play_minutes if play_minutes > 0 else 0

            caps = RATE_CAPS.get(cls, {})
            if new_rate <= caps.get("hard", float("inf")):
                break

        final_counts = _count_with_threshold(frame_detections, current_thresholds, play_seconds)
        regulation_report[cls] = {
            "original_count": original_count,
            "regulated_count": final_counts.get(cls, 0),
            "threshold_applied": round(current_threshold, 3),
            "trigger": triggers.get(cls, "rate_cap"),
        }
        current_counts[cls] = final_counts.get(cls, 0)

    return current_counts, regulation_report


def process_video_task(video_id: int, job_id: int, skill_level: int = 3, db_url: str = None):
    """
    Background task to process a video through ML models using two-pass architecture.

    Pass 1: Classify segments as play/no-play/service
    Pass 2: Run action detection only on play/service segments

    Service detection is enhanced by combining game state classification
    with action detection.

    Args:
        video_id: ID of the video to process
        job_id: ID of the processing job
        db_url: Optional database URL override
    """
    # Import here to avoid circular imports
    from ..db.engine import Session, engine
    from ..models.models import Video, VideoJob, VideoAnalytics

    session = Session(engine)

    try:
        # Update job status to processing
        job = session.get(VideoJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")

        job.status = "processing"
        job.started_at = datetime.now()
        session.commit()

        # Get video record
        video = session.get(Video, video_id)
        if not video:
            raise ValueError(f"Video {video_id} not found")

        # Resolve YOLO confidence threshold from skill level
        _skill = max(1, min(5, skill_level or video.skill_level or 3))
        conf_threshold = SKILL_LEVEL_CONF_THRESHOLD.get(_skill, 0.25)
        print(f"[Skill] Level {_skill} → conf_threshold={conf_threshold}")

        # Reuse module-level ML Manager singleton (avoids reloading weights per job)
        print(f"Loading ML Manager for video {video_id}...")
        ml_manager = get_ml_manager()
        print(f"[Model] Action detector : {ml_manager.weights_config.action_detection}")
        print(f"[Model] Ball detector   : {ml_manager.weights_config.ball_detection}")
        print(f"[Model] Court detector  : {ml_manager.weights_config.court_detection}")

        # ── Preprocessing disabled ───────────────────────────────────────────
        # The worker now processes the original upload directly. This keeps the
        # frontend video, analytics, and stored coordinates aligned 1:1.
        preprocessing_report = {
            "preprocessed": False,
            "fps_normalized": False,
            "brightness_corrected": False,
            "brightness_issue": None,
            "court_cropped": False,
            "court_bbox": None,
            "original_fps": None,
            "original_resolution": None,
            "mean_brightness": None,
            "filters_applied": [],
            "error": None,
            "serve_preprocessed": False,
            "served_filename": Path(video.path).name,
            "size_reduction_pct": 0.0,
        }
        processing_path = str(resolve_project_path(video.path))
        _court_x_offset = 0
        _court_y_offset = 0

        # Get video properties
        cap = cv2.VideoCapture(processing_path)
        if not cap.isOpened():
            raise ValueError(f"Could not open video: {processing_path}")

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        cap.release()

        # Throttled progress callback — only commits to DB when progress changes
        # by at least 2 percentage points or at least 3 seconds have elapsed since
        # the last write. Avoids excessive SQLite write contention on long videos.
        import time as _time
        _last_committed_progress = 0
        _last_commit_time = _time.monotonic()
        _PROGRESS_COMMIT_STEP = 2       # minimum % change to trigger a write
        _PROGRESS_COMMIT_INTERVAL = 3.0 # minimum seconds between writes

        def update_progress(progress):
            nonlocal _last_committed_progress, _last_commit_time
            clamped = min(int(progress), 99)
            now = _time.monotonic()
            delta_pct = clamped - _last_committed_progress
            delta_t = now - _last_commit_time
            if delta_pct >= _PROGRESS_COMMIT_STEP or delta_t >= _PROGRESS_COMMIT_INTERVAL:
                job.progress = clamped
                session.commit()
                _last_committed_progress = clamped
                _last_commit_time = now

        # ============ PASS 1: Game State Classification ============
        print("=" * 50)
        print("PASS 1: Game State Classification")
        print("=" * 50)

        game_segments, play_frame_count, no_play_frame_count = classify_game_segments(
            processing_path,
            ml_manager,
            total_frames,
            fps,
            progress_callback=update_progress
        )

        # Log segment summary
        segment_summary = defaultdict(int)
        for seg in game_segments:
            segment_summary[seg["game_state"]] += 1
        print(f"Segment distribution: {dict(segment_summary)}")

        # Rule 1: Filter short non-service segments
        game_segments, segment_merge_warnings = filter_short_segments(game_segments, fps)
        if segment_merge_warnings:
            print(f"Rule 1: Merged {len(segment_merge_warnings)} short segment(s)")

        # Rule 0: Apply game-logic sequence corrections (boundary fixes, flicker removal, etc.)
        game_segments, sequence_correction_warnings = validate_segment_sequence(game_segments, fps)
        if sequence_correction_warnings:
            print(f"Rule 0: Applied {len(sequence_correction_warnings)} sequence correction(s)")

        # Rule 2 Stage A: Insert speculative service segments before Pass 2
        game_segments, speculative_service_info = insert_speculative_services(game_segments, fps)
        if speculative_service_info:
            print(f"Rule 2A: Inserted {len(speculative_service_info)} speculative service segment(s)")

        # Compute which frame ranges to process (skip high-confidence no-play)
        processable_ranges = compute_processable_ranges(game_segments, total_frames)
        processable_frame_count = sum(end - start for start, end in processable_ranges)
        print(f"Processable ranges: {len(processable_ranges)} regions, "
              f"{processable_frame_count}/{total_frames} frames "
              f"({round(processable_frame_count / total_frames * 100, 1)}% of video)")

        # ============ PASS 2: Action Detection on Play Segments ============
        print("=" * 50)
        print("PASS 2: Action Detection (play/service segments only)")
        print("=" * 50)

        cap = cv2.VideoCapture(processing_path)

        # Create snapshot directory for annotated frame images
        snapshot_dir = UPLOADS_DIR / "snapshots" / str(video_id)
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        for old_snapshot in snapshot_dir.glob("*.jpg"):
            old_snapshot.unlink()

        # Storage for detections
        frame_detections = {}
        action_counts = defaultdict(int)
        ball_tracking = defaultdict(list)
        service_enhanced_serves = 0  # Track serves enhanced by game state
        last_action_frame = {}  # {class_name: last_frame_counted} for deduplication

        # Classes that are actual volleyball actions
        ACTION_CLASSES = {"spike", "block", "set", "receive", "serve"}

        frame_number = 0
        processed_frames = 0
        skipped_frames = 0

        print(f"Processing frames in play/service segments...")

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            frame_number += 1

            # Skip frames in high-confidence no-play regions (outside buffer zones)
            if not is_in_processable_range(frame_number, processable_ranges):
                skipped_frames += 1
                continue

            # Get current segment for service enhancement
            segment = get_segment_at_frame(game_segments, frame_number)
            is_service_segment = segment["game_state"] == "service"

            # Sample every Nth frame for efficiency
            if frame_number % ACTION_DETECTION_STEP != 0:
                continue

            try:
                # Detect actions in frame
                detections = ml_manager.detect_actions(
                    frame,
                    conf_threshold=conf_threshold,
                    iou_threshold=0.45
                )

                # Store frame detections
                frame_data = []
                for det in detections:
                    det_dict = {
                        "class_name": det.class_name,
                        "class_id": det.class_id,
                        "confidence": float(det.confidence),
                        "bbox": {
                            "x1": float(det.bbox.x1),
                            "y1": float(det.bbox.y1),
                            "x2": float(det.bbox.x2),
                            "y2": float(det.bbox.y2)
                        },
                        "game_state": segment["game_state"]
                    }

                    # SERVICE ENHANCEMENT: Boost serve confidence in service segments
                    if det.class_name.lower() == "serve" and is_service_segment:
                        original_conf = det_dict["confidence"]
                        boosted_conf = min(1.0, original_conf + SERVICE_CONFIDENCE_BOOST)
                        det_dict["confidence"] = boosted_conf
                        det_dict["service_enhanced"] = True
                        det_dict["original_confidence"] = original_conf
                        service_enhanced_serves += 1

                    frame_data.append(det_dict)

                    # Separate ball tracking from action counts
                    if det.class_name.lower() == "ball":
                        ball_tracking[str(frame_number)].append(det_dict)
                    elif det.class_name.lower() in ACTION_CLASSES:
                        # Only count actions above the confidence threshold
                        effective_conf = det_dict["confidence"]  # uses boosted conf for serves
                        if effective_conf < ACTION_COUNT_MIN_CONFIDENCE:
                            continue
                        # Use per-class cooldown if defined, otherwise default
                        cooldown = CLASS_COOLDOWN_OVERRIDES.get(
                            det.class_name.lower(), ACTION_COOLDOWN_FRAMES
                        )
                        last_frame = last_action_frame.get(det.class_name, -cooldown - 1)
                        if frame_number - last_frame > cooldown:
                            action_counts[det.class_name] += 1
                            last_action_frame[det.class_name] = frame_number
                            # Save annotated snapshot for this action event
                            try:
                                snapshot_path = snapshot_dir / f"frame_{frame_number}.jpg"
                                if not snapshot_path.exists():
                                    annotated = ml_manager.visualizer.draw_detections(
                                        frame, detections
                                    )
                                    cv2.imwrite(
                                        str(snapshot_path), annotated,
                                        [cv2.IMWRITE_JPEG_QUALITY, SNAPSHOT_JPEG_QUALITY]
                                    )
                            except Exception as e:
                                print(f"Warning: Failed to save snapshot frame {frame_number}: {e}")

                # Court-crop offset: translate all bbox coords back to original-video space.
                # Only applied when the preprocessed video was court-cropped (offsets > 0).
                if _court_x_offset or _court_y_offset:
                    for _d in frame_data:
                        _b = _d.get("bbox")
                        if _b:
                            _b["x1"] += _court_x_offset
                            _b["y1"] += _court_y_offset
                            _b["x2"] += _court_x_offset
                            _b["y2"] += _court_y_offset

                # Dedicated ball model — supplements V2 action model which lost ball class.
                # Injects a ball detection into frame_data so the ball proximity gate
                # (Layer 4) keeps working even though V2 no longer detects balls.
                if ml_manager.ball_detector is not None:
                    try:
                        ball_det = ml_manager.detect_ball(frame, conf_threshold=BALL_DETECTOR_CONF_THRESHOLD, iou_threshold=0.45)
                        if ball_det:
                            ball_dict = {
                                "class_name": "ball",
                                "class_id": 0,
                                "confidence": float(ball_det.confidence),
                                "bbox": {
                                    "x1": float(ball_det.bbox.x1),
                                    "y1": float(ball_det.bbox.y1),
                                    "x2": float(ball_det.bbox.x2),
                                    "y2": float(ball_det.bbox.y2),
                                },
                                "game_state": segment["game_state"],
                                "source": "ball_detector",
                            }
                            frame_data.append(ball_dict)
                            ball_tracking[str(frame_number)].append(ball_dict)
                    except Exception as e:
                        print(f"Warning: Ball detector failed on frame {frame_number}: {e}")

                # SERVICE ENHANCEMENT: If in service segment but no serve detected,
                # check if there's potential serve activity (could add synthetic detection)
                if is_service_segment and not any(d["class_name"].lower() == "serve" for d in frame_data):
                    # Log for analysis - potential missed serve
                    pass  # Future: could add low-confidence synthetic serve marker

                if frame_data:
                    frame_detections[str(frame_number)] = frame_data

            except Exception as e:
                print(f"Error processing frame {frame_number}: {e}")

            processed_frames += 1

            # Update progress (Pass 2 is 30-99%)
            if processed_frames % 100 == 0:
                progress = 30 + int((frame_number / total_frames) * 69)
                update_progress(progress)

        cap.release()

        # Ball detector coverage — tells us whether Layer 4 (ball proximity gate) will be active
        ball_frames_covered = sum(
            1 for dets in frame_detections.values()
            if any(d.get("source") == "ball_detector" for d in dets)
        )
        print(f"[Pass 2] Ball detector coverage: {ball_frames_covered} / {len(frame_detections)} sampled frames")

        # Cross-validate service detection (runs on raw detections before post-processing)
        cross_validation_flags = cross_validate_service(game_segments, frame_detections, fps)
        confirmed = sum(1 for f in cross_validation_flags if f["type"] == "service_confirmed")
        suspicious = sum(1 for f in cross_validation_flags if f["type"] == "service_no_serve")
        orphan = sum(1 for f in cross_validation_flags if f["type"] == "serve_no_service")
        print(f"Service cross-validation: {confirmed} confirmed, {suspicious} suspicious, {orphan} orphan serves")

        # Rule 2B disabled — no speculative segments to validate (Rule 2A off) and serves now
        # come from VideoMAE segments directly, so post-hoc YOLO-based service insertion is moot.
        initial_inference_warnings = []

        # Save raw detections before post-processing (for detection distribution analysis)
        raw_frame_detections = copy.deepcopy(frame_detections)

        # Post-process detections: temporal NMS + context/orphan penalties
        print("Post-processing detections (temporal NMS + context penalties)...")
        raw_detection_count = sum(len(v) for v in frame_detections.values())
        frame_detections, action_counts = post_process_detections(
            frame_detections, game_segments, cross_validation_flags
        )
        clean_detection_count = sum(len(v) for v in frame_detections.values())
        print(f"Post-processing complete: {raw_detection_count} -> {clean_detection_count} detections kept")

        # Apply adaptive threshold regulation
        play_seconds = sum(
            seg.get("duration_seconds", seg.get("timestamp_end", 0) - seg.get("timestamp_start", 0))
            for seg in game_segments
            if seg.get("game_state") in ("play", "service")
        )
        action_counts, regulation_report = apply_adaptive_thresholds(
            frame_detections, action_counts, play_seconds
        )

        # Replace YOLO serve detections with one synthetic serve per VideoMAE service segment.
        # YOLO serves were kept through cross-validation and post-processing so Rule 2B could
        # use them; now we discard them and anchor serves to the segment boundaries instead.
        for frame_key in list(frame_detections.keys()):
            frame_detections[frame_key] = [
                d for d in frame_detections[frame_key]
                if d.get("class_name", "").lower() != "serve"
            ]
            if not frame_detections[frame_key]:
                del frame_detections[frame_key]

        service_segs = [s for s in game_segments if s["game_state"] == "service"]
        for seg in service_segs:
            serve_frame = str(seg["start_frame"])
            synth_serve = {
                "class_name": "serve",
                "confidence": round(min(seg.get("confidence", 0.9), 0.95), 3),
                "team": None,
                "source": "videomae_segment",
            }
            if serve_frame not in frame_detections:
                frame_detections[serve_frame] = []
            frame_detections[serve_frame].append(synth_serve)

        action_counts["serve"] = len(service_segs)
        print(f"Serve synthesis: injected {len(service_segs)} VideoMAE-based serve(s), dropped YOLO serves")

        # Group detections into service-to-service rallies
        print("Grouping rallies from service segment boundaries...")
        rallies_json = group_rallies(game_segments, frame_detections, fps)
        print(f"Rally grouping complete: {len(rallies_json)} rallies identified")

        # Rule 3: Sequence inference — set->block gap -> infer spike
        inferred_events = apply_inference_rules(frame_detections, game_segments, rallies_json, fps)
        inference_warnings = sequence_correction_warnings + initial_inference_warnings + inferred_events
        print(f"Rule 3: Inferred {len(inferred_events)} event(s); total inference warnings: {len(inference_warnings)}")

        # Generate summary with final post-processed action_counts
        summary = generate_summary(
            video,
            action_counts,
            ball_tracking,
            processed_frames,
            total_frames,
            play_frame_count,
            no_play_frame_count,
            game_segments,
            service_enhanced_serves,
            segment_merge_warnings=segment_merge_warnings,
            sequence_correction_warnings=sequence_correction_warnings,
            speculative_service_info=speculative_service_info,
            inferred_events=inferred_events,
        )

        if regulation_report:
            summary["adaptive_threshold_report"] = regulation_report

        # Recompute from final merged segments to fix the double-counting caused by the
        # 16-frame overlap between adjacent VideoMAE sliding windows (window=48, stride=32).
        def _union_frame_count(segs: list, states: set) -> int:
            intervals = sorted(
                [(s["start_frame"], s["end_frame"]) for s in segs if s["game_state"] in states],
                key=lambda x: x[0],
            )
            merged: list = []
            for s, e in intervals:
                if merged and s <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], e))
                else:
                    merged.append((s, e))
            return sum(e - s for s, e in merged)

        play_frame_count = _union_frame_count(game_segments, {"play", "service"})
        no_play_frame_count = _union_frame_count(game_segments, {"no-play"})

        # Create or update analytics record
        existing = session.query(VideoAnalytics).filter(
            VideoAnalytics.video_id == video_id
        ).first()

        analytics_data = {
            "total_frames": total_frames,
            "processed_frames": processed_frames,
            "play_frames": play_frame_count,
            "skipped_frames": no_play_frame_count,
            "spikes_count": action_counts.get("spike", 0),
            "blocks_count": action_counts.get("block", 0),
            "sets_count": action_counts.get("set", 0),
            "receives_count": action_counts.get("receive", 0),
            "serves_count": action_counts.get("serve", 0),
            "detections_json": frame_detections,
            "summary_json": summary,
            "game_segments_json": game_segments,
            "cross_validation_json": cross_validation_flags,
            "raw_detections_json": raw_frame_detections,
            "rallies_json": rallies_json,
            "inference_warnings_json": inference_warnings,
            "preprocessing_json": preprocessing_report,
        }

        if existing:
            for key, value in analytics_data.items():
                setattr(existing, key, value)
        else:
            analytics = VideoAnalytics(video_id=video_id, **analytics_data)
            session.add(analytics)

        # Update job as completed
        job.status = "completed"
        job.progress = 100
        job.completed_at = datetime.now()
        session.commit()

        print(f"Video {video_id} processing completed successfully!")
        print(f"Actions detected: {dict(action_counts)}")
        print(f"Play segments: {len([s for s in game_segments if s['game_state'] != 'no-play'])}")
        print(f"Skipped frames (no-play): {no_play_frame_count}")
        print(f"Service-enhanced serves: {service_enhanced_serves}")

        return {
            "status": "completed",
            "video_id": video_id,
            "action_counts": dict(action_counts),
            "segments_count": len(game_segments),
            "play_frames": play_frame_count,
            "skipped_frames": no_play_frame_count
        }

    except Exception as e:
        # Update job as failed
        job = session.get(VideoJob, job_id)
        if job:
            job.status = "failed"
            job.error_message = str(e)
            session.commit()

        print(f"Error processing video {video_id}: {e}")
        raise

    finally:
        session.close()


def generate_summary(
    video,
    action_counts: dict,
    ball_tracking: dict,
    processed_frames: int,
    total_frames: int,
    play_frames: int,
    no_play_frames: int,
    game_segments: List[Dict],
    service_enhanced_serves: int,
    segment_merge_warnings: Optional[List[Dict]] = None,
    sequence_correction_warnings: Optional[List[Dict]] = None,
    speculative_service_info: Optional[List[Dict]] = None,
    inferred_events: Optional[List[Dict]] = None,
) -> dict:
    """Generate human-readable summary JSON with two-pass processing info."""

    # Calculate total actions
    total_actions = sum(action_counts.values())

    # Ball tracking statistics
    ball_detections_count = sum(len(detections) for detections in ball_tracking.values())
    frames_with_ball = len(ball_tracking)

    # Segment statistics
    segment_stats = defaultdict(lambda: {"count": 0, "total_duration": 0})
    for seg in game_segments:
        state = seg["game_state"]
        duration = seg["timestamp_end"] - seg["timestamp_start"]
        segment_stats[state]["count"] += 1
        segment_stats[state]["total_duration"] += duration

    return {
        "video_info": {
            "filename": video.filename or "Unknown",
            "duration_seconds": video.duration or 0,
            "resolution": f"{video.width}x{video.height}" if video.width else "Unknown",
            "fps": video.fps or 0
        },
        "processing_info": {
            "method": "two-pass (game state classification + action detection)",
            "total_frames": total_frames,
            "processed_frames": processed_frames,
            "play_frames": play_frames,
            "skipped_frames": no_play_frames,
            "efficiency": f"{round((1 - no_play_frames/total_frames) * 100, 1)}% of video analyzed" if total_frames > 0 else "N/A",
            "sampling_rate": f"every {ACTION_DETECTION_STEP}th frame within play segments"
        },
        "game_state_analysis": {
            "total_segments": len(game_segments),
            "segment_breakdown": {
                state: {
                    "segments": stats["count"],
                    "total_duration_seconds": round(stats["total_duration"], 1)
                }
                for state, stats in segment_stats.items()
            }
        },
        "action_statistics": {
            "attacks": {
                "spikes": action_counts.get("spike", 0),
                "description": "Offensive hits aimed at scoring"
            },
            "defense": {
                "blocks": action_counts.get("block", 0),
                "receives": action_counts.get("receive", 0),
                "description": "Defensive plays to prevent scoring"
            },
            "playmaking": {
                "sets": action_counts.get("set", 0),
                "description": "Passes to set up attacks"
            },
            "service": {
                "serves": action_counts.get("serve", 0),
                "service_enhanced_detections": service_enhanced_serves,
                "description": "Serve actions (enhanced by game state classification)"
            }
        },
        "ball_tracking": {
            "total_detections": ball_detections_count,
            "frames_with_ball": frames_with_ball,
            "description": "Ball position tracking (not counted as actions)"
        },
        "totals": {
            "total_actions_detected": total_actions,
            "breakdown_by_type": dict(action_counts),
            "note": "Actions detected only in play/service segments"
        },
        "inference_rules": {
            "short_segments_merged": len(segment_merge_warnings) if segment_merge_warnings else 0,
            "sequence_corrections": len(sequence_correction_warnings) if sequence_correction_warnings else 0,
            "speculative_services_inserted": len(speculative_service_info) if speculative_service_info else 0,
            "inferred_events": len(inferred_events) if inferred_events else 0,
        },
    }


# For running directly (testing)
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Process a video for volleyball analytics")
    parser.add_argument("--video_id", type=int, required=True, help="Video ID to process")
    parser.add_argument("--job_id", type=int, required=True, help="Job ID")

    args = parser.parse_args()
    process_video_task(args.video_id, args.job_id)
