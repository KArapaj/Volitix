"""
RQ + Redis queue configuration for background video processing jobs.

The FastAPI upload endpoint enqueues `process_video_task(video_id, job_id, skill_level)`
onto `video_queue`; `run_worker.py` (project root) consumes the queue.
"""
from redis import Redis
from rq import Queue

from ..core.config import settings


# ── Redis connection ─────────────────────────────────────────────────────────
redis_conn = Redis(
    host=settings.REDIS_HOST,
    port=settings.REDIS_PORT,
    db=settings.REDIS_DB,
)

# ── Queue ─────────────────────────────────────────────────────────────────────
# Long-form video processing: allow up to 2h per job.
VIDEO_JOB_TIMEOUT = 60 * 60 * 2

video_queue = Queue(
    "video_processing",
    connection=redis_conn,
    default_timeout=VIDEO_JOB_TIMEOUT,
)


def enqueue_video_processing(video_id: int, job_id: int, skill_level: int = 3):
    """Enqueue a video for ML processing. Returns the RQ Job."""
    # Local import to keep the heavy ML imports out of FastAPI startup.
    from .video_processor import process_video_task

    return video_queue.enqueue(
        process_video_task,
        kwargs={
            "video_id": video_id,
            "job_id": job_id,
            "skill_level": skill_level,
        },
        job_timeout=VIDEO_JOB_TIMEOUT,
    )
