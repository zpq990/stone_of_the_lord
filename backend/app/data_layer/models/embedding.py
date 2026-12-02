"""Auxiliary embedding index table for retrieval/RAG."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import Index, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.data_layer.models.user_owned import UserOwnedMixin
from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin

EMBEDDING_DIMENSION = 512


class EmbeddingDoc(
    UUIDPrimaryKeyMixin,
    TenantMixin,
    UserOwnedMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "embedding_doc"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", name="uq_embedding_doc_entity"),
        Index("ix_embedding_doc_owner", "tenant_id", "user_id", "entity_type"),
        Index(
            "ix_embedding_doc_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    doc_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSION),
        nullable=False,
    )


__all__ = ["EMBEDDING_DIMENSION", "EmbeddingDoc"]
