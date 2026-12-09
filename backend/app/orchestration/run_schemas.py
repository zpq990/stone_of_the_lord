"""API schemas for orchestration runs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.agents.video.schemas import CardPlanOut, ImageSelectionOut
from app.common.schemas import CamelModel

DEFAULT_BRIEF = "根据客户资料生成口播视频"


class OrchestrationRunCreate(CamelModel):
    brief: str = Field(default=DEFAULT_BRIEF, max_length=2000)
    kind: Literal["data_video"] = "data_video"
    customer_card_ids: list[UUID] = Field(min_length=1, max_length=10)
    visit_record_ids: list[UUID] | None = Field(default=None, max_length=50)
    visit_limit_per_customer: int = Field(default=5, ge=0, le=10)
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
    def _normalize_brief(cls, value: str) -> str:
        text = value.strip()
        return text or DEFAULT_BRIEF


class OrchestrationStepOut(CamelModel):
    seq: int
    name: str
    status: str
    progress: int
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class SourceCustomerOut(CamelModel):
    id: UUID
    name: str
    company: str | None = None
    title: str | None = None
    tags: list[str] = Field(default_factory=list)
    visit_count: int = 0


class SourceVisitOut(CamelModel):
    id: UUID
    customer_id: UUID
    visited_at: str
    result: str | None = None
    excerpt: str = ""


class SourceSnapshotOut(CamelModel):
    customers: list[SourceCustomerOut] = Field(default_factory=list)
    visits: list[SourceVisitOut] = Field(default_factory=list)
    truncated: bool = False


class OrchestrationRunOut(CamelModel):
    id: UUID
    task_id: UUID
    kind: str
    status: str
    brief: str
    progress: int = 0
    stage: str | None = None
    error: str | None = None
    video_job_id: UUID | None = None
    video_agent_task_id: UUID | None = None
    output_material_id: UUID | None = None
    download_url: str | None = None
    attempts: int = 0
    created_at: datetime
    updated_at: datetime


class OrchestrationRunDetail(OrchestrationRunOut):
    steps: list[OrchestrationStepOut] = Field(default_factory=list)
    sources: SourceSnapshotOut = Field(default_factory=SourceSnapshotOut)
    image_source: Literal["library", "generate"] = "library"
    image_material_ids: list[UUID] = Field(default_factory=list)
    image_selection: ImageSelectionOut | None = None
    card_plan: CardPlanOut | None = None
    audio_material_id: UUID | None = None


class OrchestrationRunCreated(CamelModel):
    run_id: UUID
    task_id: UUID
    status: str
    status_url: str
    stream_url: str
    run_url: str


class OrchestrationRunPage(CamelModel):
    items: list[OrchestrationRunOut]
    next_cursor: str | None = None
    has_more: bool = False
