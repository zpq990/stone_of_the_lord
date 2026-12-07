"""Research agent schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from app.common.schemas import CamelModel


class ResearchRequest(CamelModel):
    topic: str = Field(min_length=1, max_length=2000)
    model: str | None = None
    use_search: bool = True
    depth: Literal["standard", "deep"] = "standard"


class ResearchReportOut(CamelModel):
    id: UUID
    title: str
    topic: str | None = None
    summary: str | None = None
    content_md: str
    citations: list[Any] = Field(default_factory=list)
    sources: list[Any] = Field(default_factory=list)
    created_at: datetime


class ResearchReportPage(CamelModel):
    items: list[ResearchReportOut]
    next_cursor: str | None = None
    has_more: bool
