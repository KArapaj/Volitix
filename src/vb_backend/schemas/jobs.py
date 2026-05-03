"""
Pydantic schemas for the VideoJob endpoints.

Mirrors the TypeScript `VideoJob` interface in `frontend/src/services/api.ts`.
"""
from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict


JobStatus = Literal["pending", "processing", "completed", "failed"]


class VideoJobBaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    video_id: int
    status: JobStatus
    progress: float = 0.0
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class VideoJobStatusSchema(VideoJobBaseSchema):
    """Returned by GET /api/jobs/{id} — same shape as the base."""
    pass


class VideoJobCreateSchema(BaseModel):
    video_id: int
    status: JobStatus = "pending"
    progress: float = 0.0
