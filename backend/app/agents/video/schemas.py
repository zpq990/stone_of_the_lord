"""Video agent API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.common.schemas import CamelModel


class VideoJobCreate(CamelModel):
    brief: str = Field(min_length=1, max_length=2000)
    image_source: Literal["library", "generate"] = "library"
    image_material_ids: list[UUID] = Field(default_factory=list)
    audio_material_id: UUID | None = None
    model: str | None = None
    subtitles: bool = False
    tts: bool = False
    tts_voice: str | None = Field(default=None, max_length=64)
    tts_rate: str | None = Field(default=None, max_length=16)
    storyboard: bool = False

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


class TTSVoiceOut(CamelModel):
    id: str
    label: str
    locale: str
    gender: Literal["female", "male"]


class TTSOptionsOut(CamelModel):
    voices: list[TTSVoiceOut]
    rates: list[str]
    default_voice: str
    default_rate: str


class VideoInputOut(CamelModel):
    id: UUID
    type: str
    role: str
    filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    download_url: str


class VideoCueOut(CamelModel):
    start: float
    end: float
    text: str


class VideoWordOut(CamelModel):
    start: float
    end: float
    text: str


class SubtitleTimingOut(CamelModel):
    source: Literal["tts", "estimated"]
    cues: list[VideoCueOut] = Field(default_factory=list)
    words: list[VideoWordOut] = Field(default_factory=list)


class StoryboardShotOut(CamelModel):
    index: int
    sentence_start: int | None = None
    sentence_end: int | None = None
    start: float
    end: float
    duration: float
    visual: str = ""
    text: str = ""
    image_indexes: list[int] = Field(default_factory=list)


class StoryboardPlanOut(CamelModel):
    source: Literal["llm", "fallback"]
    shots: list[StoryboardShotOut] = Field(default_factory=list)


class ImageSelectionOut(CamelModel):
    mode: Literal["manual", "auto", "mixed"]
    source: Literal["none", "llm", "fallback"]
    requested: int = 0
    target: int = 0
    candidates: int = 0
    selected: list[UUID] = Field(default_factory=list)
    auto_material_ids: list[UUID] = Field(default_factory=list)


class GeneratedCardOut(CamelModel):
    index: int
    kind: Literal["cover", "customer", "summary"]
    title: str
    customer_id: UUID | None = None
    visit_count: int | None = None


class CardPlanOut(CamelModel):
    source: Literal["pillow"]
    width: int
    height: int
    truncated: bool = False
    cards: list[GeneratedCardOut] = Field(default_factory=list)


class VideoJobOut(CamelModel):
    id: UUID
    task_id: UUID
    status: str
    brief: str
    image_source: Literal["library", "generate"] = "library"
    script: str | None = None
    image_material_ids: list[UUID] = Field(default_factory=list)
    audio_material_id: UUID | None = None
    output_material_id: UUID | None = None
    subtitles: bool = False
    tts: bool = False
    tts_voice: str | None = None
    tts_rate: str | None = None
    storyboard: bool = False
    progress: int
    error: str | None = None
    download_url: str | None = None
    created_at: datetime
    updated_at: datetime


class VideoJobDetail(VideoJobOut):
    subtitle_timing: SubtitleTimingOut | None = None
    storyboard_plan: StoryboardPlanOut | None = None
    image_selection: ImageSelectionOut | None = None
    card_plan: CardPlanOut | None = None
    inputs: list[VideoInputOut] = Field(default_factory=list)


class VideoJobPage(CamelModel):
    items: list[VideoJobOut]
    next_cursor: str | None = None
    has_more: bool
