"""
All read/write endpoints under /api/analytics/{video_id}/.

These endpoints serve the React dashboard. Data is read from VideoAnalytics
JSON columns; mutating endpoints (segment correction, court-config, feedback,
cross-validation override) write back to the same row.
"""
import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ...core.config import UPLOADS_DIR, resolve_project_path
from ...db.engine import get_db
from ...models.models import DetectionFeedback, Video, VideoAnalytics
from ...schemas.analytics import (
    ActionStatsSchema,
    AddGameSegmentSchema,
    CourtConfigSchema,
    CrossValidationDataSchema,
    CrossValidationOverrideSchema,
    CrossValidationSummary,
    DetectionDistributionSchema,
    DetectionFeedbackSchema,
    FeedbackSubmissionSchema,
    GameSegmentsDataSchema,
    InferenceWarningsDataSchema,
    RalliesDataSchema,
    TimelineDataSchema,
    UpdateGameSegmentSchema,
    VideoAnalyticsSummarySchema,
    VideoUrlDataSchema,
)
from ...workers.video_processor import (
    ACTION_COOLDOWN_FRAMES,
    ACTION_COUNT_MIN_CONFIDENCE,
    CLASS_COOLDOWN_OVERRIDES,
    cross_validate_service,
    group_rallies,
)

logger = logging.getLogger(__name__)
router = APIRouter()

ACTION_CLASSES = {"spike", "block", "set", "receive", "serve"}


# ── Helpers ───────────────────────────────────────────────────────────────────
def _get_va(db: Session, video_id: int) -> VideoAnalytics:
    va = db.query(VideoAnalytics).filter(VideoAnalytics.video_id == video_id).first()
    if not va:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No analytics found for video {video_id}",
        )
    return va


def _load_json(value: Any, default: Any) -> Any:
    """SQLAlchemy JSON columns may already be parsed or still be a string."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return default


def _video_fps(video: Video, fallback: float = 30.0) -> float:
    return float(video.fps) if video and video.fps else fallback


def _action_class(det: Dict) -> str:
    return (det.get("class_name") or "").lower()


# ── /stats ────────────────────────────────────────────────────────────────────
@router.get("/{video_id}/stats", response_model=ActionStatsSchema)
def get_action_stats(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    spikes = va.spikes_count or 0
    blocks = va.blocks_count or 0
    sets = va.sets_count or 0
    receives = va.receives_count or 0
    # Derive serves from game_segments_json so it always matches the timeline band,
    # regardless of when the video was processed or whether serves_count is stale.
    segments = _load_json(va.game_segments_json, [])
    serves = sum(1 for s in segments if s.get("game_state") == "service")
    return ActionStatsSchema(
        spikes=spikes,
        blocks=blocks,
        sets=sets,
        receives=receives,
        serves=serves,
        total=spikes + blocks + sets + receives + serves,
    )


# ── /summary ──────────────────────────────────────────────────────────────────
@router.get("/{video_id}/summary", response_model=VideoAnalyticsSummarySchema)
def get_summary(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    summary = _load_json(va.summary_json, {})
    return VideoAnalyticsSummarySchema(video_id=video_id, summary=summary)


# ── /timeline ─────────────────────────────────────────────────────────────────
@router.get("/{video_id}/timeline", response_model=TimelineDataSchema)
def get_action_timeline(video_id: int, db: Session = Depends(get_db)):
    """
    Deduplicated action events across the whole video.

    Uses the same per-class cooldown as `video_processor.py` so that the
    timeline matches the action counts shown in /stats.
    """
    va = _get_va(db, video_id)
    video = db.get(Video, video_id)
    fps = _video_fps(video)

    detections = _load_json(va.detections_json, {})
    feedbacks = (
        db.query(DetectionFeedback)
        .filter(DetectionFeedback.video_id == video_id)
        .all()
    )
    feedback_by_frame_action: Dict[tuple, DetectionFeedback] = {
        (fb.frame, fb.original_action.lower()): fb for fb in feedbacks
    }

    snapshot_dir = UPLOADS_DIR / "snapshots" / str(video_id)

    events: List[Dict] = []
    last_seen: Dict[str, int] = {}

    for frame_str in sorted(detections.keys(), key=lambda x: int(x)):
        frame_num = int(frame_str)
        for det in detections[frame_str]:
            cls = _action_class(det)
            if cls not in ACTION_CLASSES:
                continue
            conf = float(det.get("confidence", 0.0))
            if conf < ACTION_COUNT_MIN_CONFIDENCE:
                continue

            cooldown = CLASS_COOLDOWN_OVERRIDES.get(cls, ACTION_COOLDOWN_FRAMES)
            last = last_seen.get(cls, -cooldown - 1)
            if frame_num - last <= cooldown:
                continue
            last_seen[cls] = frame_num

            snapshot_url = None
            sp = snapshot_dir / f"frame_{frame_num}.jpg"
            if sp.exists():
                snapshot_url = f"/snapshots/{video_id}/frame_{frame_num}.jpg"

            fb = feedback_by_frame_action.get((frame_num, cls))
            fb_payload = (
                DetectionFeedbackSchema.model_validate(fb).model_dump() if fb else None
            )

            events.append({
                "frame": frame_num,
                "timestamp": round(frame_num / fps, 2),
                "action": cls,
                "confidence": round(conf, 3),
                "snapshot_url": snapshot_url,
                "feedback": fb_payload,
                "team": det.get("team"),
                "court_x": det.get("court_x"),
                "court_y": det.get("court_y"),
                "track_id": det.get("track_id"),
            })

    events.sort(key=lambda e: e["frame"])
    total_frames = va.total_frames or (int(events[-1]["frame"]) if events else 0)
    duration_seconds = (video.duration if video and video.duration else round(total_frames / fps, 2))

    return TimelineDataSchema(
        video_id=video_id,
        duration_seconds=duration_seconds,
        fps=fps,
        total_frames=total_frames or 0,
        events=events,
    )


# ── /game-segments ────────────────────────────────────────────────────────────
def _segments_payload(va: VideoAnalytics, video: Video) -> Dict:
    fps = _video_fps(video)
    segments = _load_json(va.game_segments_json, [])
    stats: Dict[str, Dict[str, float]] = defaultdict(lambda: {"count": 0, "total_duration_seconds": 0.0})
    for seg in segments:
        state = seg.get("game_state", "unknown")
        dur = (seg.get("timestamp_end", 0) - seg.get("timestamp_start", 0)) or 0
        stats[state]["count"] += 1
        stats[state]["total_duration_seconds"] += float(dur)
    for s in stats.values():
        s["total_duration_seconds"] = round(s["total_duration_seconds"], 2)

    return {
        "video_id": va.video_id,
        "duration_seconds": (video.duration if video and video.duration else 0.0) or 0.0,
        "fps": fps,
        "total_frames": va.total_frames or 0,
        "play_frames": va.play_frames or 0,
        "skipped_frames": va.skipped_frames or 0,
        "segments": segments,
        "segment_statistics": dict(stats),
    }


@router.get("/{video_id}/game-segments", response_model=GameSegmentsDataSchema)
def get_game_segments(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    video = db.get(Video, video_id)
    return _segments_payload(va, video)


@router.post("/{video_id}/game-segments", response_model=GameSegmentsDataSchema)
def add_game_segment(
    video_id: int,
    payload: AddGameSegmentSchema,
    db: Session = Depends(get_db),
):
    va = _get_va(db, video_id)
    video = db.get(Video, video_id)
    fps = _video_fps(video)

    segments = list(_load_json(va.game_segments_json, []))
    new_seg = {
        "start_frame": int(payload.timestamp_start * fps),
        "end_frame": int(payload.timestamp_end * fps),
        "timestamp_start": round(payload.timestamp_start, 2),
        "timestamp_end": round(payload.timestamp_end, 2),
        "game_state": payload.game_state,
        "confidence": 1.0,
        "manually_corrected": True,
        "source": "manual_add",
    }
    segments.append(new_seg)
    segments.sort(key=lambda s: s.get("start_frame", 0))
    va.game_segments_json = segments
    db.commit()
    db.refresh(va)
    return _segments_payload(va, video)


@router.put("/{video_id}/game-segments/{segment_index}")
def update_game_segment(
    video_id: int,
    segment_index: int,
    payload: UpdateGameSegmentSchema,
    db: Session = Depends(get_db),
):
    """
    Correct a segment's game_state. Re-runs cross-validation and rally grouping
    so downstream views stay consistent without rerunning the ML models.
    """
    va = _get_va(db, video_id)
    video = db.get(Video, video_id)
    fps = _video_fps(video)

    segments = list(_load_json(va.game_segments_json, []))
    if segment_index < 0 or segment_index >= len(segments):
        raise HTTPException(status_code=400, detail=f"segment_index {segment_index} out of range")

    seg = dict(segments[segment_index])
    if payload.game_state is not None:
        seg["game_state"] = payload.game_state
    seg["manually_corrected"] = True
    segments[segment_index] = seg

    # Resync VideoMAE-based serves: strip old serve detections, inject one per service segment.
    detections = _load_json(va.detections_json, {})
    for frame_key in list(detections.keys()):
        detections[frame_key] = [
            d for d in detections[frame_key]
            if d.get("class_name", "").lower() != "serve"
        ]
        if not detections[frame_key]:
            del detections[frame_key]

    service_segs = [s for s in segments if s["game_state"] == "service"]
    for s in service_segs:
        frame_key = str(s["start_frame"])
        if frame_key not in detections:
            detections[frame_key] = []
        detections[frame_key].append({
            "class_name": "serve",
            "confidence": round(min(s.get("confidence", 0.9), 0.95), 3),
            "team": None,
            "source": "videomae_segment",
        })

    cross_val_flags = cross_validate_service(segments, detections, fps)
    rallies = group_rallies(segments, detections, fps)

    va.game_segments_json = segments
    va.detections_json = detections
    va.serves_count = len(service_segs)
    va.cross_validation_json = cross_val_flags
    va.rallies_json = rallies
    db.commit()

    return {"status": "success", "segment_index": segment_index, "segment": seg}


# ── /video-url ────────────────────────────────────────────────────────────────
@router.get("/{video_id}/video-url", response_model=VideoUrlDataSchema)
def get_video_url(video_id: int, db: Session = Depends(get_db)):
    video = db.get(Video, video_id)
    if not video:
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")
    # Match the static mount in app.py: /videos/<filename>
    fname = Path(video.path).name
    return VideoUrlDataSchema(video_id=video_id, video_url=f"/videos/{fname}")


# ── /cross-validation ─────────────────────────────────────────────────────────
def _cv_payload(va: VideoAnalytics) -> Dict:
    flags = list(_load_json(va.cross_validation_json, []))
    summary = CrossValidationSummary(
        service_confirmed=sum(1 for f in flags if f.get("type") == "service_confirmed"),
        service_no_serve=sum(1 for f in flags if f.get("type") == "service_no_serve"),
        serve_no_service=sum(1 for f in flags if f.get("type") == "serve_no_service"),
    )
    return {"video_id": va.video_id, "flags": flags, "summary": summary.model_dump()}


@router.get("/{video_id}/cross-validation", response_model=CrossValidationDataSchema)
def get_cross_validation(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    return _cv_payload(va)


@router.put("/{video_id}/cross-validation/{flag_index}")
def update_cross_validation_flag(
    video_id: int,
    flag_index: int,
    payload: CrossValidationOverrideSchema,
    db: Session = Depends(get_db),
):
    va = _get_va(db, video_id)
    flags = list(_load_json(va.cross_validation_json, []))
    if flag_index < 0 or flag_index >= len(flags):
        raise HTTPException(status_code=400, detail=f"flag_index {flag_index} out of range")
    flag = dict(flags[flag_index])
    flag["user_override"] = payload.user_override
    flags[flag_index] = flag
    va.cross_validation_json = flags
    db.commit()
    return flag


# ── /court-config ─────────────────────────────────────────────────────────────
@router.get("/{video_id}/court-config", response_model=CourtConfigSchema)
def get_court_config(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    cfg = _load_json(va.court_config_json, {}) or {}
    cfg.setdefault("team_a_name", "Team A")
    cfg.setdefault("team_b_name", "Team B")
    return cfg


@router.put("/{video_id}/court-config")
def set_court_config(
    video_id: int,
    payload: CourtConfigSchema,
    db: Session = Depends(get_db),
):
    """
    Persist team names + frame dimensions and re-attribute existing detections
    to the new display names. Does NOT re-run any ML model.
    """
    va = _get_va(db, video_id)
    new_cfg = payload.model_dump(exclude_none=True)
    existing = _load_json(va.court_config_json, {}) or {}
    merged = {**existing, **new_cfg}

    # Re-run jersey-color team attribution (display-name remapping only).
    try:
        from ...workers.team_attribution import attribute_teams_by_jersey_color

        detections = _load_json(va.detections_json, {})
        # Pass 3 results historically lived in player_tracking_json; that column
        # was removed. We pass None — the attributor will report
        # method=unavailable and clear team labels rather than guess spatially.
        updated_dets, _team_stats, _meta = attribute_teams_by_jersey_color(
            detections,
            None,
            team_a_name=merged.get("team_a_name", "Team A"),
            team_b_name=merged.get("team_b_name", "Team B"),
        )
        va.detections_json = updated_dets
    except Exception as e:
        logger.warning("Team re-attribution failed for video %s: %s", video_id, e)

    va.court_config_json = merged
    db.commit()
    db.refresh(va)
    return {"court_config": merged}


# ── /rallies ──────────────────────────────────────────────────────────────────
@router.get("/{video_id}/rallies", response_model=RalliesDataSchema)
def get_rallies(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    raw = _load_json(va.rallies_json, [])

    # Normalise: stored as either a bare list of rallies or a wrapped dict.
    if isinstance(raw, dict):
        rallies = raw.get("rallies", [])
        transition_matrix = raw.get("transition_matrix", {})
        total = raw.get("total_rallies", len(rallies))
    else:
        rallies = raw
        transition_matrix = {}
        total = len(rallies)

    # Build a transition matrix on-the-fly if not stored.
    if not transition_matrix:
        tm: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for r in rallies:
            seq = r.get("action_sequence", []) or []
            for a, b in zip(seq, seq[1:]):
                tm[a][b] += 1
        transition_matrix = {k: dict(v) for k, v in tm.items()}

    # Attach inferred events to their rally (stored separately in inference_warnings_json).
    inferred_all = _load_json(va.inference_warnings_json, [])
    inferred_by_rally: Dict[int, list] = defaultdict(list)
    for w in inferred_all:
        if w.get("inferred") and w.get("rally_index") is not None:
            inferred_by_rally[int(w["rally_index"])].append(w)
    for rally in rallies:
        rally["inferred_events"] = inferred_by_rally.get(rally.get("rally_index", -1), [])

    return {
        "video_id": video_id,
        "rallies": rallies,
        "transition_matrix": transition_matrix,
        "total_rallies": total,
    }


# ── /detection-distribution ───────────────────────────────────────────────────
def _bucket_label(conf: float) -> str:
    """0.0–1.0 confidence → 10% bucket label like '50-60'."""
    if conf >= 1.0:
        return "90-100"
    lo = int(conf * 10) * 10
    return f"{lo}-{lo + 10}"


def _count_dets(dets_json: Dict, *, classes: set, min_conf: float = 0.0) -> Dict[str, int]:
    counts: Dict[str, int] = defaultdict(int)
    for frame_dets in dets_json.values():
        if not isinstance(frame_dets, list):
            continue
        for det in frame_dets:
            cls = _action_class(det)
            if cls not in classes:
                continue
            if float(det.get("confidence", 0)) < min_conf:
                continue
            counts[cls] += 1
    return dict(counts)


@router.get("/{video_id}/detection-distribution", response_model=DetectionDistributionSchema)
def get_detection_distribution(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    raw = _load_json(va.raw_detections_json, {}) or {}
    clean = _load_json(va.detections_json, {}) or {}

    # Confidence histogram per class (from raw if present, else clean).
    source = raw if raw else clean
    buckets: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for frame_dets in source.values():
        if not isinstance(frame_dets, list):
            continue
        for det in frame_dets:
            cls = _action_class(det)
            if cls not in ACTION_CLASSES:
                continue
            buckets[cls][_bucket_label(float(det.get("confidence", 0)))] += 1
    buckets_out = {k: dict(v) for k, v in buckets.items()}

    summary = _load_json(va.summary_json, {}) or {}
    regulation_report = summary.get("adaptive_threshold_report")

    # Per-stage counts: raw / nms / regulated.
    raw_counts = _count_dets(raw, classes=ACTION_CLASSES) if raw else {}
    nms_counts = _count_dets(clean, classes=ACTION_CLASSES)
    regulated_counts = {
        "spike": va.spikes_count or 0,
        "block": va.blocks_count or 0,
        "set": va.sets_count or 0,
        "receive": va.receives_count or 0,
        "serve": va.serves_count or 0,
    }

    classes_seen = set(raw_counts) | set(nms_counts) | set(regulated_counts)
    action_counts_by_stage = {
        cls: {
            "raw": raw_counts.get(cls, 0),
            "nms": nms_counts.get(cls, 0),
            "regulated": regulated_counts.get(cls, 0),
        }
        for cls in classes_seen
    }

    # play_seconds — derived from game_segments_json.
    segments = _load_json(va.game_segments_json, []) or []
    play_seconds = sum(
        max(0.0, (s.get("timestamp_end", 0) - s.get("timestamp_start", 0)))
        for s in segments
        if s.get("game_state") in ("play", "service")
    )

    return {
        "buckets": buckets_out,
        "raw_data_available": bool(raw),
        "regulation_report": regulation_report,
        "play_seconds": round(float(play_seconds), 2),
        "action_counts_by_stage": action_counts_by_stage,
    }


# ── /inference-warnings ───────────────────────────────────────────────────────
@router.get("/{video_id}/inference-warnings", response_model=InferenceWarningsDataSchema)
def get_inference_warnings(video_id: int, db: Session = Depends(get_db)):
    va = _get_va(db, video_id)
    raw = _load_json(va.inference_warnings_json, [])
    if isinstance(raw, dict):
        warnings = raw.get("warnings", [])
    else:
        warnings = raw or []
    return {"analytics_id": va.id, "warnings": warnings}


# ── /feedback ─────────────────────────────────────────────────────────────────
@router.get("/{video_id}/feedback", response_model=List[DetectionFeedbackSchema])
def list_feedback(video_id: int, db: Session = Depends(get_db)):
    return (
        db.query(DetectionFeedback)
        .filter(DetectionFeedback.video_id == video_id)
        .order_by(DetectionFeedback.id.asc())
        .all()
    )


@router.post(
    "/{video_id}/feedback",
    response_model=DetectionFeedbackSchema,
    status_code=status.HTTP_201_CREATED,
)
def submit_feedback(
    video_id: int,
    payload: FeedbackSubmissionSchema,
    db: Session = Depends(get_db),
):
    # Make sure the video exists (FK target) before inserting.
    if not db.get(Video, video_id):
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")

    fb = DetectionFeedback(
        video_id=video_id,
        frame=payload.frame,
        original_action=payload.original_action,
        feedback_type=payload.feedback_type,
        corrected_action=payload.corrected_action,
        confidence=payload.confidence,
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return fb


@router.delete("/{video_id}/feedback/{feedback_id}")
def delete_feedback(video_id: int, feedback_id: int, db: Session = Depends(get_db)):
    fb = (
        db.query(DetectionFeedback)
        .filter(DetectionFeedback.id == feedback_id, DetectionFeedback.video_id == video_id)
        .first()
    )
    if not fb:
        raise HTTPException(status_code=404, detail=f"Feedback {feedback_id} not found")
    db.delete(fb)
    db.commit()
    return {"status": "success", "message": "Feedback deleted"}


# ── /download ─────────────────────────────────────────────────────────────────
@router.get("/{video_id}/download")
def download_analytics(video_id: int, db: Session = Depends(get_db)):
    """Full analytics JSON dump — streamed as application/json with a filename."""
    va = _get_va(db, video_id)
    video = db.get(Video, video_id)

    payload = {
        "video": {
            "id": video.id if video else video_id,
            "filename": getattr(video, "filename", None),
            "duration": getattr(video, "duration", None),
            "fps": getattr(video, "fps", None),
            "width": getattr(video, "width", None),
            "height": getattr(video, "height", None),
        },
        "action_counts": {
            "spike": va.spikes_count or 0,
            "block": va.blocks_count or 0,
            "set": va.sets_count or 0,
            "receive": va.receives_count or 0,
            "serve": va.serves_count or 0,
        },
        "summary": _load_json(va.summary_json, {}),
        "game_segments": _load_json(va.game_segments_json, []),
        "cross_validation": _load_json(va.cross_validation_json, []),
        "rallies": _load_json(va.rallies_json, []),
        "inference_warnings": _load_json(va.inference_warnings_json, []),
        "preprocessing": _load_json(va.preprocessing_json, {}),
        "court_config": _load_json(va.court_config_json, {}),
        "detections": _load_json(va.detections_json, {}),
    }
    headers = {"Content-Disposition": f'attachment; filename="analytics_video_{video_id}.json"'}
    return JSONResponse(content=payload, headers=headers)


# ── DELETE /{video_id} ────────────────────────────────────────────────────────
@router.delete("/{video_id}")
def delete_analytics(video_id: int, db: Session = Depends(get_db)):
    """Delete the video file, snapshots, and all analytics rows."""
    video = db.get(Video, video_id)
    if not video:
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")

    # Best-effort filesystem cleanup — do not fail the request if files are gone.
    try:
        if video.path:
            video_file = resolve_project_path(video.path)
            if video_file.exists():
                video_file.unlink()
    except Exception as e:
        logger.warning("Failed to remove video file %s: %s", video.path, e)

    snap_dir = UPLOADS_DIR / "snapshots" / str(video_id)
    if snap_dir.exists():
        try:
            for child in snap_dir.glob("*"):
                try:
                    child.unlink()
                except Exception:
                    pass
            snap_dir.rmdir()
        except Exception as e:
            logger.warning("Failed to clean snapshot dir %s: %s", snap_dir, e)

    # ON DELETE CASCADE removes VideoAnalytics, VideoJob, DetectionFeedback rows.
    db.delete(video)
    db.commit()
    return {"status": "success", "message": f"Video {video_id} and analytics deleted"}
