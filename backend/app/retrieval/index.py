"""Embedding document indexing for generated content and orchestration runs."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.ids import new_uuid7
from app.data_layer.models.embedding import EmbeddingDoc
from app.embeddings.base import EmbeddingProvider
from app.messaging.events import Event

logger = logging.getLogger(__name__)

SessionFactory = async_sessionmaker[AsyncSession]

INDEXED_ENTITIES = {"research_report", "copywriting", "orchestration_run"}


@dataclass(frozen=True)
class EmbeddingDocument:
    entity_id: UUID
    title: str
    text: str
    metadata: dict[str, Any]
    content_hash: str


def _as_uuid(value: Any) -> UUID | None:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def build_document(
    entity_type: str,
    record: dict[str, Any],
    *,
    entity_id: Any = None,
) -> EmbeddingDocument | None:
    resolved_id = _as_uuid(record.get("id") or entity_id)
    if resolved_id is None:
        return None

    parts: tuple[Any, ...]
    if entity_type == "research_report":
        title = str(record.get("title") or record.get("topic") or "").strip()
        parts = (
            record.get("title"),
            record.get("topic"),
            record.get("summary"),
            record.get("content_md"),
        )
        url = f"/research/{resolved_id}"
        summary = str(record.get("summary") or "")
        metadata = {
            "title": title,
            "url": url,
            "summary": summary,
            "createdAt": record.get("created_at"),
        }
    elif entity_type == "copywriting":
        title = str(record.get("purpose") or "").strip()
        parts = (
            record.get("purpose"),
            record.get("style"),
            record.get("audience"),
            record.get("content_md"),
        )
        url = f"/copywriting/{resolved_id}"
        summary = " · ".join(
            str(value) for value in (record.get("style"), record.get("audience")) if value
        )
        metadata = {
            "title": title,
            "url": url,
            "summary": summary,
            "createdAt": record.get("created_at"),
        }
    elif entity_type == "orchestration_run":
        title = str(record.get("brief") or "").strip() or "客户数据编排"
        raw_snapshot = record.get("source_snapshot")
        snapshot: dict[str, Any] = raw_snapshot if isinstance(raw_snapshot, dict) else {}
        customers = [item for item in snapshot.get("customers") or [] if isinstance(item, dict)]
        visits = [item for item in snapshot.get("visits") or [] if isinstance(item, dict)]
        customer_parts = [
            " ".join(
                str(item.get(key) or "").strip() for key in ("name", "company", "title")
            ).strip()
            for item in customers
        ]
        visit_parts = [
            " ".join(
                str(item.get(key) or "").strip() for key in ("visitedAt", "result", "excerpt")
            ).strip()
            for item in visits
        ]
        parts = (record.get("brief"), *customer_parts, *visit_parts)
        url = f"/video/runs/{resolved_id}"
        summary = f"{len(customers)} 位客户 · {len(visits)} 条拜访记录"
        metadata = {
            "title": title,
            "url": url,
            "summary": summary,
            "createdAt": record.get("created_at"),
        }
    else:
        return None

    text = "\n".join(str(part) for part in parts if part).strip()[:2000]
    if not text:
        return None
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return EmbeddingDocument(
        entity_id=resolved_id,
        title=title,
        text=text,
        metadata=metadata,
        content_hash=content_hash,
    )


class VectorIndexService:
    def __init__(
        self,
        session_factory: SessionFactory,
        provider: EmbeddingProvider,
    ) -> None:
        self.session_factory = session_factory
        self.provider = provider

    async def handle_event(self, event: Event) -> None:
        if event.aggregate_type not in INDEXED_ENTITIES:
            return
        try:
            await self.index_record(
                event.aggregate_type,
                event.tenant_id,
                event.user_id,
                event.payload,
                entity_id=event.aggregate_id,
            )
        except Exception:
            logger.warning(
                "embedding index failed",
                extra={
                    "entity_type": event.aggregate_type,
                    "entity_id": str(event.aggregate_id),
                },
                exc_info=True,
            )

    async def index_record(
        self,
        entity_type: str,
        tenant_id: UUID,
        user_id: UUID,
        record: dict[str, Any],
        *,
        entity_id: Any = None,
    ) -> None:
        document = build_document(entity_type, record, entity_id=entity_id)
        if document is None:
            return

        async with self.session_factory() as session:
            existing = await session.scalar(
                select(EmbeddingDoc.content_hash).where(
                    EmbeddingDoc.entity_type == entity_type,
                    EmbeddingDoc.entity_id == document.entity_id,
                    EmbeddingDoc.tenant_id == tenant_id,
                    EmbeddingDoc.user_id == user_id,
                )
            )
        if existing == document.content_hash:
            return

        vector = (await self.provider.embed([document.text]))[0]

        async with self.session_factory() as session:
            stmt = pg_insert(EmbeddingDoc).values(
                id=new_uuid7(),
                tenant_id=tenant_id,
                user_id=user_id,
                entity_type=entity_type,
                entity_id=document.entity_id,
                title=document.title,
                content=document.text,
                doc_metadata=document.metadata,
                content_hash=document.content_hash,
                embedding=vector,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["entity_type", "entity_id"],
                set_={
                    "title": stmt.excluded.title,
                    "content": stmt.excluded.content,
                    "doc_metadata": stmt.excluded.doc_metadata,
                    "content_hash": stmt.excluded.content_hash,
                    "embedding": stmt.excluded.embedding,
                    "updated_at": func.now(),
                },
            )
            await session.execute(stmt)
            await session.commit()
