"""Sales agent request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from app.common.schemas import CamelModel


class CustomerCardCreate(CamelModel):
    name: str = Field(min_length=1, max_length=128)
    company: str | None = None
    title: str | None = None
    phone: str | None = None
    wechat: str | None = None
    email: str | None = None
    address: str | None = None
    tags: list[str] = Field(default_factory=list)
    remark: str | None = None
    source: Literal["manual", "ocr"] = "manual"
    avatar_material_id: UUID | None = None


class CustomerCardUpdate(CamelModel):
    version: int
    name: str | None = None
    company: str | None = None
    title: str | None = None
    phone: str | None = None
    wechat: str | None = None
    email: str | None = None
    address: str | None = None
    tags: list[str] | None = None
    remark: str | None = None
    avatar_material_id: UUID | None = None


class CustomerCardOut(CamelModel):
    id: UUID
    name: str
    company: str | None = None
    title: str | None = None
    phone: str | None = None
    wechat: str | None = None
    email: str | None = None
    address: str | None = None
    tags: list[str] = Field(default_factory=list)
    remark: str | None = None
    source: str
    avatar_material_id: UUID | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class CustomerCardPage(CamelModel):
    items: list[CustomerCardOut]
    next_cursor: str | None = None
    has_more: bool


class VisitPlanCreate(CamelModel):
    customer_id: UUID
    planned_at: datetime
    location: str | None = None
    purpose: str | None = None


class VisitPlanUpdate(CamelModel):
    version: int
    planned_at: datetime | None = None
    location: str | None = None
    purpose: str | None = None
    status: Literal["planned", "visited", "cancelled"] | None = None


class VisitPlanOut(CamelModel):
    id: UUID
    customer_id: UUID
    planned_at: datetime
    location: str | None = None
    purpose: str | None = None
    status: str
    version: int
    created_at: datetime
    updated_at: datetime


class VisitPlanPage(CamelModel):
    items: list[VisitPlanOut]
    next_cursor: str | None = None
    has_more: bool


class VisitRecordCreate(CamelModel):
    customer_id: UUID
    plan_id: UUID | None = None
    visited_at: datetime | None = None
    content: str = Field(min_length=1)
    result: str | None = None
    next_actions: list[Any] = Field(default_factory=list)
    attachments: list[Any] = Field(default_factory=list)


class VisitRecordOut(CamelModel):
    id: UUID
    customer_id: UUID
    plan_id: UUID | None = None
    visited_at: datetime
    content: str
    result: str | None = None
    next_actions: list[Any] = Field(default_factory=list)
    attachments: list[Any] = Field(default_factory=list)
    version: int
    created_at: datetime
    updated_at: datetime


class VisitRecordPage(CamelModel):
    items: list[VisitRecordOut]
    next_cursor: str | None = None
    has_more: bool
