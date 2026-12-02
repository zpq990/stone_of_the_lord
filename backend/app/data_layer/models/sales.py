"""Sales domain models: customer cards, visit plans, visit records."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.data_layer.models.user_owned import UserOwnedMixin
from app.db.base import (
    Base,
    TenantMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    VersionMixin,
)


class CustomerCard(
    UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, TimestampMixin, VersionMixin, Base
):
    __tablename__ = "customer_card"
    __table_args__ = (
        CheckConstraint("source IN ('manual', 'ocr')", name="source"),
        Index("ix_customer_card_user_id", "user_id"),
        Index("ix_customer_card_user_name", "user_id", "name"),
        Index("ix_customer_card_user_created_id", "user_id", "created_at", "id"),
        Index("ix_customer_card_tags", "tags", postgresql_using="gin"),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str | None] = mapped_column(String(128), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    wechat: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    avatar_material_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("material.id"), nullable=True
    )


class VisitPlan(
    UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, TimestampMixin, VersionMixin, Base
):
    __tablename__ = "visit_plan"
    __table_args__ = (
        CheckConstraint("status IN ('planned', 'visited', 'cancelled')", name="status"),
        Index("ix_visit_plan_user_planned", "user_id", "planned_at"),
        Index("ix_visit_plan_customer", "customer_id"),
        Index("ix_visit_plan_user_created_id", "user_id", "created_at", "id"),
    )

    customer_id: Mapped[UUID] = mapped_column(ForeignKey("customer_card.id"), nullable=False)
    planned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="planned")


class VisitRecord(
    UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, TimestampMixin, VersionMixin, Base
):
    __tablename__ = "visit_record"
    __table_args__ = (
        Index("ix_visit_record_customer", "customer_id"),
        Index("ix_visit_record_user_visited", "user_id", "visited_at"),
        Index("ix_visit_record_user_created_id", "user_id", "created_at", "id"),
    )

    customer_id: Mapped[UUID] = mapped_column(ForeignKey("customer_card.id"), nullable=False)
    plan_id: Mapped[UUID | None] = mapped_column(ForeignKey("visit_plan.id"), nullable=True)
    visited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_actions: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    attachments: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )


__all__ = ["CustomerCard", "VisitPlan", "VisitRecord"]
