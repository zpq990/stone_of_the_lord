"""Research agent HTTP routes (SSE generation + history)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.agents.research.schemas import (
    ResearchReportOut,
    ResearchReportPage,
    ResearchRequest,
)
from app.agents.research.service import ResearchService
from app.auth.deps import require_scopes
from app.common.errors import get_trace_id
from app.common.pagination import PageParams, page_params
from app.common.principal import Principal
from app.common.sse import sse_response
from app.data_layer.deps import get_data_layer
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService

router = APIRouter(prefix="/api/v1/agents", tags=["research"])

ResearchPrincipal = Annotated[Principal, Depends(require_scopes("research:rw"))]


def get_research_service(request: Request) -> ResearchService:
    return ResearchService(
        settings=request.app.state.settings,
        data_layer=request.app.state.data_layer,
        search=request.app.state.search_tool,
        runner=request.app.state.generation_runner,
        retrieval=getattr(request.app.state, "retrieval", None),
    )


@router.post(
    "/research",
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def generate_research(
    payload: ResearchRequest,
    request: Request,
    principal: ResearchPrincipal,
    service: Annotated[ResearchService, Depends(get_research_service)],
) -> StreamingResponse:
    stream = await service.start(principal, payload, get_trace_id(request))
    return sse_response(stream, kind="research")


@router.get("/research", response_model=ResearchReportPage)
async def list_research(
    principal: ResearchPrincipal,
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
    page: Annotated[PageParams, Depends(page_params)],
    q: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None, alias="createdFrom"),
    created_to: datetime | None = Query(default=None, alias="createdTo"),
) -> ResearchReportPage:
    ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
    if created_from or created_to:
        ranges["created_at"] = (created_from, created_to)
    result = await data_layer.list(
        "research_report",
        principal.tenant_id,
        principal.user_id,
        page,
        FilterSet(ranges=ranges, q=q),
    )
    return ResearchReportPage(
        items=[ResearchReportOut.model_validate(item) for item in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.get("/research/{report_id}", response_model=ResearchReportOut)
async def get_research(
    report_id: UUID,
    principal: ResearchPrincipal,
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
) -> ResearchReportOut:
    result = await data_layer.get(
        "research_report", report_id, principal.tenant_id, principal.user_id
    )
    return ResearchReportOut.model_validate(result)
