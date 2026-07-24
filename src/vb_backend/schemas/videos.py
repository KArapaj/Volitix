from pathlib import Path
from typing import Optional
from pydantic import BaseModel, ConfigDict


class VideoCreateSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    camera_type_id: Optional[int] = None
    path: str

    def video_name(self):
        return Path(self.path).name


class VideoBaseSchema(VideoCreateSchema):
    id: int = None
    filename: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[float] = None
    duration: Optional[float] = None
    file_size: Optional[int] = None
