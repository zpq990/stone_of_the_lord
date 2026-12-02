"""Vector/keyword/hybrid retrieval over the embedding index."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, replace
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.data_layer.models.embedding import EmbeddingDoc
from app.embeddings.base import EmbeddingProvider

logger = logging.getLogger(__name__)

RetrievalMode = Literal["vector", "hybrid", "keyword"]
SessionFactory = async_sessionmaker[AsyncSession]
RRF_K = 60


@dataclass(frozen=True)
class RetrievalHit:
    entity_type: str
    entity_id: UUID
    title: str
    snippet: str
    url: str
    score: float
    source: str


@dataclass(frozen=True)
class RetrievalResult:
    hits: list[RetrievalHit]
    degraded: bool


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(value: str, limit: int = 240) -> str:
    text = re.sub(r"^#{1,6}\s*", "", value).replace("**", "").strip()
    text = " ".join(text.split())
    return text if len(text) <= limit else f"{text[:limit]}…"


def _hit_from_doc(
    doc: EmbeddingDoc,
    *,
    score: float,
    source: str,
) -> RetrievalHit:
    summary = str(doc.doc_metadata.get("summary") or "")
    return RetrievalHit(
        entity_type=doc.entity_type,
        entity_id=doc.entity_id,
        title=doc.title or str(doc.doc_metadata.get("title") or ""),
        snippet=_snippet(summary or doc.content),
        url=str(doc.doc_metadata.get("url") or ""),
        score=score,
        source=source,
    )


class RetrievalService:
    def __init__(
        self,
        session_factory: SessionFactory,
        provider: EmbeddingProvider | None,
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.provider = provider
        self.settings = settings

    def _filters(
        self,
        tenant_id: UUID,
        user_id: UUID,
        entity_types: tuple[str, ...] | None,
    ) -> list[Any]:
        filters: list[Any] = [
            EmbeddingDoc.tenant_id == tenant_id,
            EmbeddingDoc.user_id == user_id,
        ]
        if entity_types:
            filters.append(EmbeddingDoc.entity_type.in_(entity_types))
        return filters

    async def _vector_hits(
        self,
        vector: list[float],
        tenant_id: UUID,
        user_id: UUID,
        entity_types: tuple[str, ...] | None,
        limit: int,
    ) -> list[RetrievalHit]:
        distance = EmbeddingDoc.embedding.cosine_distance(vector)
        stmt = (
            select(EmbeddingDoc, (1 - distance).label("score"))
            .where(*self._filters(tenant_id, user_id, entity_types))
            .where((1 - distance) >= self.settings.retrieval_min_score)
            .order_by(distance)
            .limit(limit)
        )
        async with self.session_factory() as session:
            rows = (await session.execute(stmt)).all()
        return [_hit_from_doc(doc, score=float(score), source="vector") for doc, score in rows]

    async def _keyword_hits(
        self,
        query: str,
        tenant_id: UUID,
        user_id: UUID,
        entity_types: tuple[str, ...] | None,
        limit: int,
    ) -> list[RetrievalHit]:
        pattern = f"%{_escape_like(query.lower())}%"
        condition = or_(
            func.lower(EmbeddingDoc.title).like(pattern, escape="\\"),
            func.lower(EmbeddingDoc.content).like(pattern, escape="\\"),
        )
        stmt = (
            select(EmbeddingDoc)
            .where(*self._filters(tenant_id, user_id, entity_types))
            .where(condition)
            .order_by(EmbeddingDoc.created_at.desc())
            .limit(limit)
        )
        async with self.session_factory() as session:
            rows = (await session.execute(stmt)).scalars().all()
        return [
            _hit_from_doc(doc, score=1.0 / (rank + 1), source="keyword")
            for rank, doc in enumerate(rows)
        ]

    @staticmethod
    def _rrf(
        vector_hits: list[RetrievalHit],
        keyword_hits: list[RetrievalHit],
        limit: int,
    ) -> list[RetrievalHit]:
        scores: dict[tuple[str, UUID], float] = {}
        hits: dict[tuple[str, UUID], RetrievalHit] = {}
        sources: dict[tuple[str, UUID], str] = {}

        for rank, hit in enumerate(vector_hits):
            key = (hit.entity_type, hit.entity_id)
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
            hits.setdefault(key, hit)
            sources[key] = "vector"

        for rank, hit in enumerate(keyword_hits):
            key = (hit.entity_type, hit.entity_id)
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
            if key in hits:
                sources[key] = "hybrid"
            else:
                hits[key] = hit
                sources[key] = "keyword"

        ordered = sorted(
            scores.items(),
            key=lambda item: (-item[1], item[0][0], str(item[0][1])),
        )
        return [
            replace(hits[key], score=score, source=sources[key]) for key, score in ordered[:limit]
        ]

    async def search(
        self,
        query: str,
        *,
        tenant_id: UUID,
        user_id: UUID,
        entity_types: tuple[str, ...] | None = None,
        top_k: int | None = None,
        mode: RetrievalMode = "hybrid",
    ) -> RetrievalResult:
        text = query.strip()
        if not text:
            return RetrievalResult(hits=[], degraded=False)

        limit = max(1, min(top_k or self.settings.retrieval_top_k, 20))
        branch_limit = limit * 4
        degraded = False

        vector: list[float] | None = None
        if self.provider is not None and mode in {"vector", "hybrid"}:
            try:
                vectors = await asyncio.wait_for(
                    self.provider.embed([text]),
                    timeout=self.settings.retrieval_timeout_seconds,
                )
                vector = vectors[0]
            except Exception:
                logger.warning("query embedding unavailable; falling back to keyword")
                degraded = True
        elif mode == "vector":
            degraded = True

        if vector is None and mode == "vector":
            keyword_hits = await self._keyword_hits(
                text, tenant_id, user_id, entity_types, branch_limit
            )
            return RetrievalResult(hits=keyword_hits[:limit], degraded=True)

        vector_hits: list[RetrievalHit] = []
        if vector is not None and mode in {"vector", "hybrid"}:
            vector_hits = await self._vector_hits(
                vector, tenant_id, user_id, entity_types, branch_limit
            )
            if mode == "vector":
                return RetrievalResult(hits=vector_hits[:limit], degraded=False)

        if mode == "keyword":
            keyword_hits = await self._keyword_hits(
                text, tenant_id, user_id, entity_types, branch_limit
            )
            return RetrievalResult(hits=keyword_hits[:limit], degraded=degraded)

        keyword_hits = await self._keyword_hits(
            text, tenant_id, user_id, entity_types, branch_limit
        )
        if vector is None:
            return RetrievalResult(hits=keyword_hits[:limit], degraded=True)
        return RetrievalResult(
            hits=self._rrf(vector_hits, keyword_hits, limit),
            degraded=degraded,
        )
