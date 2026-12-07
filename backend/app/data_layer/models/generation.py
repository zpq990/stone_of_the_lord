"""Generation & task models (research, copywriting, agent tasks)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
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
)


class ResearchReport(UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, Base):
    __tablename__ = "research_report"
    __table_args__ = (Index("ix_research_report_user_created", "user_id", "created_at"),)

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    topic: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    sources: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Copywriting(UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, Base):
    __tablename__ = "copywriting"
    __table_args__ = (Index("ix_copywriting_user_created", "user_id", "created_at"),)

    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    style: Mapped[str | None] = mapped_column(String(64), nullable=True)
    audience: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    platforms: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentTask(UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, TimestampMixin, Base):
    __tablename__ = "agent_task"
    __table_args__ = (
        CheckConstraint(
            "type IN ('sales', 'research', 'copywriting', 'video', 'orchestration', 'general')",
            name="type",
        ),
        CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="status"),
        UniqueConstraint("idempotency_key", name="uq_agent_task_idempotency_key"),
        Index("ix_agent_task_user_created", "user_id", "created_at"),
        Index("ix_agent_task_status_lease", "status", "lease_expires_at"),
    )

    type: Mapped[str] = mapped_column(String(32), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["AgentTask", "Copywriting", "ResearchReport"]
