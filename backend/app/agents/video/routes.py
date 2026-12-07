"""Video agent HTTP routes (async jobs + history)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.agents.video.schemas import (
    VideoJobCreate,
    VideoJobCreated,
    VideoJobDetail,
    VideoJobOut,
    VideoJobPage,
)
from app.agents.video.service import VideoService
from app.auth.deps import require_scopes
from app.common.errors import Forbidden, ServiceUnavailable, get_trace_id
from app.common.idempotency import IdempotencyGuard, idempotency_guard
from app.common.pagination import PageParams, page_params
from app.common.principal import Principal

router = APIRouter(prefix="/api/v1/agents/video", tags=["video"])

VideoPrincipal = Annotated[Principal, Depends(require_scopes("video:rw"))]
PageDep = Annotated[PageParams, Depends(page_params)]
GuardDep = Annotated[IdempotencyGuard, Depends(idempotency_guard)]


def get_video_service(request: Request) -> VideoService:
    runner = getattr(request.app.state, "video_job_runner", None)
    if runner is None:
        raise ServiceUnavailable("Video agent is not configured")
    return VideoService(
        settings=request.app.state.settings,
        data_layer=request.app.state.data_layer,
        runner=runner,
    )


VideoServiceDep = Annotated[VideoService, Depends(get_video_service)]


def _reject_service_principal(principal: Principal) -> None:
    if principal.is_service:
        raise Forbidden(
            "Service tokens cannot create video jobs",
            details={"reason": "service_principal"},
        )


@router.post("/jobs", response_model=VideoJobCreated, status_code=202)
async def create_video_job(
    payload: VideoJobCreate,
    request: Request,
    principal: VideoPrincipal,
    service: VideoServiceDep,
    guard: GuardDep,
) -> VideoJobCreated:
    _reject_service_principal(principal)
    created = await service.create_job(principal, payload, get_trace_id(request))
    await guard.complete(202, created.model_dump(by_alias=True, mode="json"))
    return created


@router.get("/jobs", response_model=VideoJobPage)
async def list_video_jobs(
    principal: VideoPrincipal,
    service: VideoServiceDep,
    page: PageDep,
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None, alias="createdFrom"),
    created_to: datetime | None = Query(default=None, alias="createdTo"),
) -> VideoJobPage:
    _reject_service_principal(principal)
    return await service.list_jobs(
        principal,
        page,
        status=status,
        q=q,
        created_from=created_from,
        created_to=created_to,
    )


@router.get("/jobs/{job_id}", response_model=VideoJobDetail)
async def get_video_job(
    job_id: UUID,
    principal: VideoPrincipal,
    service: VideoServiceDep,
) -> VideoJobDetail:
    _reject_service_principal(principal)
    return await service.get_job_detail(principal, job_id)


@router.get("/jobs/{job_id}/status", response_model=VideoJobOut)
async def get_video_job_status(
    job_id: UUID,
    principal: VideoPrincipal,
    service: VideoServiceDep,
) -> VideoJobOut:
    _reject_service_principal(principal)
    return await service.get_job(principal, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=VideoJobOut)
async def cancel_video_job(
    job_id: UUID,
    principal: VideoPrincipal,
    service: VideoServiceDep,
) -> VideoJobOut:
    _reject_service_principal(principal)
    return await service.cancel(principal, job_id)
