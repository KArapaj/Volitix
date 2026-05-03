"""
Job-status polling endpoints.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ...db.engine import get_db
from ...models.models import VideoJob
from ...schemas.jobs import VideoJobStatusSchema

router = APIRouter()


@router.get("/{job_id}", response_model=VideoJobStatusSchema)
def get_job_status(job_id: int, db: Session = Depends(get_db)):
    job = db.get(VideoJob, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found")
    return job


@router.get("/video/{video_id}", response_model=VideoJobStatusSchema)
def get_job_by_video(video_id: int, db: Session = Depends(get_db)):
    """Returns the most recent job for a given video."""
    job = (
        db.query(VideoJob)
        .filter(VideoJob.video_id == video_id)
        .order_by(VideoJob.id.desc())
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No job found for video {video_id}",
        )
    return job
