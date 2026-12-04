"""Video agent API schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field, field_validator

from app.common.schemas import CamelModel


class VideoJobCreate(CamelModel):
    brief: str = Field(min_length=1, max_length=2000)
    image_material_ids: list[UUID] = Field(min_length=1)
    audio_material_id: UUID | None = None
    model: str | None = None
    subtitles: bool = False
    tts: bool = False

    @field_validator("brief")
    @classmethod
    def _strip_brief(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("brief must not be blank")
        return stripped


class VideoJobCreated(CamelModel):
    job_id: UUID
    task_id: UUID
    status: str
    status_url: str
    stream_url: str
    job_url: str


class VideoInputOut(CamelModel):
    id: UUID
    type: str
    role: str
    filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    download_url: str


class VideoJobOut(CamelModel):
    id: UUID
    task_id: UUID
    status: str
    brief: str
    script: str | None = None
    image_material_ids: list[UUID] = Field(default_factory=list)
    audio_material_id: UUID | None = None
    output_material_id: UUID | None = None
    subtitles: bool = False
    tts: bool = False
    progress: int
    error: str | None = None
    download_url: str | None = None
    created_at: datetime
    updated_at: datetime


class VideoJobDetail(VideoJobOut):
    inputs: list[VideoInputOut] = Field(default_factory=list)


class VideoJobPage(CamelModel):
    items: list[VideoJobOut]
    next_cursor: str | None = None
    has_more: bool
