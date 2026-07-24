"""
POST /api/upload/  — accept a multipart video upload and start a processing job.

Pipeline:
    1. Stream the file to uploads/videos/
    2. Probe metadata with OpenCV (width, height, fps, duration, frame count)
    3. Create Video, VideoAnalytics, VideoJob rows
    4. Enqueue the worker; on enqueue failure the job is marked `failed`
       and the request returns 503.
"""
import asyncio
import logging
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

import cv2
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from ...core.config import UPLOADS_DIR
from ...db.engine import get_db
from ...models.models import Video, VideoAnalytics, VideoJob
from ...workers.queue_config import enqueue_video_processing

logger = logging.getLogger(__name__)
router = APIRouter()

# Static-mounted directory (matches /videos/ static mount in app.py).
UPLOAD_DIR = UPLOADS_DIR / "videos"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _probe_video(path: str) -> dict:
    """OpenCV-based metadata probe. Runs in a thread — never on the event loop."""
    info = {"width": None, "height": None, "fps": None, "duration": None, "total_frames": None}
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return info
    try:
        info["width"] = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or None
        info["height"] = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or None
        info["fps"] = float(cap.get(cv2.CAP_PROP_FPS)) or None
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        info["total_frames"] = total or None
        if info["fps"] and total:
            info["duration"] = round(total / info["fps"], 2)
    finally:
        cap.release()
    return info


def _save_upload_blocking(upload_file: UploadFile, dest: Path) -> int:
    """Copy a SpooledTemporaryFile to disk; return bytes written."""
    upload_file.file.seek(0)
    with dest.open("wb") as out:
        shutil.copyfileobj(upload_file.file, out)
    return dest.stat().st_size


@router.post("/", status_code=status.HTTP_201_CREATED)
async def upload_video(
    file: UploadFile = File(...),
    skill_level: Optional[int] = Form(None),
    db: Session = Depends(get_db),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")

    # Resolve the skill level (1-5; default 3).
    sl = 3
    if skill_level is not None:
        try:
            sl = max(1, min(5, int(skill_level)))
        except (TypeError, ValueError):
            sl = 3

    # Build a unique filename so two uploads of the same name don't collide.
    suffix = Path(file.filename).suffix or ".mp4"
    stored_name = f"{int(time.time())}_{uuid.uuid4().hex[:8]}{suffix}"
    dest_path = UPLOAD_DIR / stored_name

    # Heavy disk + cv2 work — keep the event loop responsive.
    try:
        size = await asyncio.to_thread(_save_upload_blocking, file, dest_path)
    except Exception as e:
        logger.exception("Upload failed while writing %s", dest_path)
        raise HTTPException(status_code=500, detail=f"Failed to save uploaded file: {e}")

    meta = await asyncio.to_thread(_probe_video, str(dest_path))

    # ── Create DB rows ────────────────────────────────────────────────
    video = Video(
        # Stored root-relative so the DB stays portable across machines/checkouts;
        # consumers resolve it via resolve_project_path().
        path=f"uploads/videos/{stored_name}",
        filename=file.filename,
        file_size=size,
        width=meta["width"],
        height=meta["height"],
        fps=meta["fps"],
        duration=meta["duration"],
        skill_level=sl,
    )
    db.add(video)
    db.commit()
    db.refresh(video)

    analytics = VideoAnalytics(
        video_id=video.id,
        total_frames=meta["total_frames"],
    )
    db.add(analytics)

    job = VideoJob(video_id=video.id, status="pending", progress=0.0)
    db.add(job)
    db.commit()
    db.refresh(job)

    # ── Enqueue ───────────────────────────────────────────────────────
    try:
        enqueue_video_processing(video_id=video.id, job_id=job.id, skill_level=sl)
    except Exception as e:
        logger.exception("Failed to enqueue processing job for video %s", video.id)
        job.status = "failed"
        job.error_message = f"Failed to enqueue processing job: {e}"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Could not enqueue processing job — is Redis/the worker running? ({e})",
        )

    return {
        "video_id": video.id,
        "job_id": job.id,
        "filename": file.filename,
        "status": job.status,
    }
