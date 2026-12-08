"""Copywriting agent HTTP routes (SSE generation + history)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.agents.copywriting.schemas import (
    CopywritingOut,
    CopywritingPage,
    CopywritingRequest,
)
from app.agents.copywriting.service import CopywritingService
from app.auth.deps import require_scopes
from app.common.errors import get_trace_id
from app.common.pagination import PageParams, page_params
from app.common.principal import Principal
from app.common.sse import sse_response
from app.data_layer.deps import get_data_layer
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService

router = APIRouter(prefix="/api/v1/agents", tags=["copywriting"])

CopyPrincipal = Annotated[Principal, Depends(require_scopes("copywriting:rw"))]


def get_copywriting_service(request: Request) -> CopywritingService:
    return CopywritingService(
        settings=request.app.state.settings,
        data_layer=request.app.state.data_layer,
        search=request.app.state.search_tool,
        runner=request.app.state.generation_runner,
        retrieval=getattr(request.app.state, "retrieval", None),
    )


@router.post(
    "/copywriting",
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def generate_copywriting(
    payload: CopywritingRequest,
    request: Request,
    principal: CopyPrincipal,
    service: Annotated[CopywritingService, Depends(get_copywriting_service)],
) -> StreamingResponse:
    stream = await service.start(principal, payload, get_trace_id(request))
    return sse_response(stream, kind="copywriting")


@router.get("/copywriting", response_model=CopywritingPage)
async def list_copywriting(
    principal: CopyPrincipal,
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
    page: Annotated[PageParams, Depends(page_params)],
    q: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None, alias="createdFrom"),
    created_to: datetime | None = Query(default=None, alias="createdTo"),
) -> CopywritingPage:
    ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
    if created_from or created_to:
        ranges["created_at"] = (created_from, created_to)
    result = await data_layer.list(
        "copywriting",
        principal.tenant_id,
        principal.user_id,
        page,
        FilterSet(ranges=ranges, q=q),
    )
    return CopywritingPage(
        items=[CopywritingOut.model_validate(item) for item in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.get("/copywriting/{copy_id}", response_model=CopywritingOut)
async def get_copywriting(
    copy_id: UUID,
    principal: CopyPrincipal,
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
) -> CopywritingOut:
    result = await data_layer.get("copywriting", copy_id, principal.tenant_id, principal.user_id)
    return CopywritingOut.model_validate(result)
