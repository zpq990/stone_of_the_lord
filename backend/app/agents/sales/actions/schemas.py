"""Natural-language sales action request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from app.agents.sales.schemas import CustomerCardOut
from app.common.schemas import CamelModel


class SalesActionClientContext(CamelModel):
    customer_id: UUID | None = None
    time_zone: str | None = None


class SalesActionPlanRequest(CamelModel):
    input: str = Field(min_length=1, max_length=2000)
    client_context: SalesActionClientContext | None = None


class SalesActionPreviewItem(CamelModel):
    label: str
    value: str


class SalesActionCandidate(CamelModel):
    id: UUID
    name: str
    company: str | None = None
    title: str | None = None


class SalesActionPlanResponse(CamelModel):
    status: Literal["needs_confirmation", "needs_clarification", "completed"]
    action: str | None = None
    action_label: str | None = None
    summary: str | None = None
    pending_action_id: UUID | None = None
    expires_at: datetime | None = None
    preview: list[SalesActionPreviewItem] = Field(default_factory=list)
    message: str | None = None
    candidates: list[SalesActionCandidate] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    items: list[CustomerCardOut] = Field(default_factory=list)
    links: dict[str, str] = Field(default_factory=dict)


class SalesActionConfirmResponse(CamelModel):
    status: Literal["created"] = "created"
    action: str
    message: str
    entity: dict[str, Any]
    links: dict[str, str] = Field(default_factory=dict)


class SalesActionCancelResponse(CamelModel):
    status: Literal["cancelled"] = "cancelled"
    message: str = "已取消该操作"
