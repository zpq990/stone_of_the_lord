"""Video task model (async口播 video generation)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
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


class VideoTask(UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, TimestampMixin, Base):
    __tablename__ = "video_task"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="status",
        ),
        CheckConstraint("progress >= 0 AND progress <= 100", name="progress"),
        CheckConstraint("image_source IN ('library', 'generate')", name="image_source"),
        UniqueConstraint("agent_task_id", name="uq_video_task_agent_task_id"),
        Index("ix_video_task_user_created", "user_id", "created_at"),
        Index("ix_video_task_status_lease", "status", "lease_expires_at"),
    )

    agent_task_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    brief: Mapped[str] = mapped_column(Text, nullable=False)
    image_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="library", server_default=text("'library'")
    )
    input_material_ids: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    audio_material_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    subtitles: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    tts: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    tts_voice: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tts_rate: Mapped[str | None] = mapped_column(String(16), nullable=True)
    storyboard: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    subtitle_timing: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    storyboard_plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    image_selection: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    card_plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    script: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    output_material_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    progress: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["VideoTask"]
