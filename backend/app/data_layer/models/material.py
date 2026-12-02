"""Material (uploaded / generated file) model."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.data_layer.models.user_owned import UserOwnedMixin
from app.db.base import Base, TenantMixin, UUIDPrimaryKeyMixin


class Material(UUIDPrimaryKeyMixin, TenantMixin, UserOwnedMixin, Base):
    __tablename__ = "material"
    __table_args__ = (
        CheckConstraint("type IN ('image', 'audio', 'video', 'text', 'document')", name="type"),
        CheckConstraint("source IN ('user_upload', 'agent_generated')", name="source"),
        Index("ix_material_user_id", "user_id"),
        Index("ix_material_checksum", "checksum"),
    )

    type: Mapped[str] = mapped_column(String(16), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="user_upload")
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


__all__ = ["Material"]
