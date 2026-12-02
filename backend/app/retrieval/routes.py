"""Internal retrieval HTTP endpoint (service-to-service)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import get_user_context, require_service_jwt
from app.common.errors import ServiceUnavailable
from app.retrieval.schemas import (
    RetrievalHitOut,
    RetrievalSearchRequest,
    RetrievalSearchResponse,
)
from app.retrieval.service import RetrievalService

router = APIRouter(prefix="/internal/retrieval", tags=["internal"])


def get_retrieval(request: Request) -> RetrievalService:
    service = getattr(request.app.state, "retrieval", None)
    if not isinstance(service, RetrievalService):
        raise ServiceUnavailable("Retrieval is not configured")
    return service


@router.post("/search", response_model=RetrievalSearchResponse)
async def search_retrieval(
    payload: RetrievalSearchRequest,
    _principal: Annotated[object, Depends(require_service_jwt)],
    context: Annotated[tuple[UUID, UUID], Depends(get_user_context)],
    retrieval: Annotated[RetrievalService, Depends(get_retrieval)],
) -> RetrievalSearchResponse:
    user_id, tenant_id = context
    result = await retrieval.search(
        payload.query,
        tenant_id=tenant_id,
        user_id=user_id,
        entity_types=tuple(payload.entities) if payload.entities else None,
        top_k=payload.top_k,
        mode=payload.mode,
    )
    return RetrievalSearchResponse(
        results=[
            RetrievalHitOut(
                entity_type=hit.entity_type,
                entity_id=hit.entity_id,
                title=hit.title,
                snippet=hit.snippet,
                url=hit.url,
                score=hit.score,
                source=hit.source,
            )
            for hit in result.hits
        ],
        degraded=result.degraded,
    )
