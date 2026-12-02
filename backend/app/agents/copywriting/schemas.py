"""Copywriting agent schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.common.schemas import CamelModel


class CopywritingRequest(CamelModel):
    purpose: str = Field(min_length=1, max_length=64)
    style: str | None = Field(default=None, max_length=64)
    audience: str | None = Field(default=None, max_length=128)
    platforms: list[str] = Field(default_factory=list, max_length=5)
    model: str | None = None
    use_search: bool = True


class CopywritingOut(CamelModel):
    id: UUID
    purpose: str
    style: str | None = None
    audience: str | None = None
    content_md: str
    citations: list[Any] = Field(default_factory=list)
    platforms: list[Any] = Field(default_factory=list)
    created_at: datetime


class CopywritingPage(CamelModel):
    items: list[CopywritingOut]
    next_cursor: str | None = None
    has_more: bool
