"""Orchestration models: runs and steps for cross-agent workflows."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.data_layer.models.user_owned import UserOwnedMixin
from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin

_RUN_STATUSES = "'queued', 'running', 'completed', 'failed'"
_STEP_STATUSES = "'queued', 'running', 'completed', 'failed'"


class OrchestrationRun(UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, TimestampMixin, Base):
    __tablename__ = "orchestration_run"
    __table_args__ = (
        CheckConstraint("kind IN ('data_video')", name="kind"),
        CheckConstraint(f"status IN ({_RUN_STATUSES})", name="status"),
        CheckConstraint("progress >= 0 AND progress <= 100", name="progress"),
        UniqueConstraint("agent_task_id", name="uq_orchestration_run_agent_task_id"),
        Index("ix_orchestration_run_user_created", "user_id", "created_at"),
        Index("ix_orchestration_run_status_lease", "status", "lease_expires_at"),
    )

    agent_task_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="data_video", server_default=text("'data_video'")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="queued", server_default=text("'queued'")
    )
    brief: Mapped[str] = mapped_column(Text, nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    source_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    video_task_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    progress: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OrchestrationStep(UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, TimestampMixin, Base):
    __tablename__ = "orchestration_step"
    __table_args__ = (
        CheckConstraint("name IN ('collect', 'video')", name="name"),
        CheckConstraint(f"status IN ({_STEP_STATUSES})", name="status"),
        CheckConstraint("progress >= 0 AND progress <= 100", name="progress"),
        UniqueConstraint("run_id", "seq", name="uq_orchestration_step_run_seq"),
        Index("ix_orchestration_step_run", "run_id"),
    )

    run_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    seq: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    # Fencing token copied from the owning run at creation. Steps follow the
    # run's lease, so they carry no lease/heartbeat of their own.
    owner_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="queued", server_default=text("'queued'")
    )
    progress: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    output: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["OrchestrationRun", "OrchestrationStep"]
