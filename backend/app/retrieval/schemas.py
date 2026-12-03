"""Schemas for the internal retrieval endpoint."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.common.schemas import CamelModel


class RetrievalSearchRequest(CamelModel):
    query: str = Field(min_length=1, max_length=2000)
    entities: list[Literal["research_report", "copywriting", "orchestration_run"]] | None = None
    top_k: int = Field(default=3, ge=1, le=20)
    mode: Literal["vector", "hybrid", "keyword"] = "hybrid"


class RetrievalHitOut(CamelModel):
    entity_type: str
    entity_id: UUID
    title: str
    snippet: str
    url: str
    score: float
    source: str


class RetrievalSearchResponse(CamelModel):
    results: list[RetrievalHitOut]
    degraded: bool
