"""Orchestration run HTTP routes (data -> video)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.auth.deps import require_scopes
from app.common.errors import Forbidden, ServiceUnavailable, get_trace_id
from app.common.idempotency import IdempotencyGuard, idempotency_guard
from app.common.pagination import PageParams, page_params
from app.common.principal import Principal
from app.common.scopes import SALES_RW, VIDEO_RW
from app.orchestration.run_schemas import (
    OrchestrationRunCreate,
    OrchestrationRunCreated,
    OrchestrationRunDetail,
    OrchestrationRunOut,
    OrchestrationRunPage,
)
from app.orchestration.run_service import OrchestrationService

router = APIRouter(prefix="/api/v1/agents/orchestration", tags=["orchestration"])

OrchestrationPrincipal = Annotated[Principal, Depends(require_scopes(SALES_RW, VIDEO_RW))]
PageDep = Annotated[PageParams, Depends(page_params)]
GuardDep = Annotated[IdempotencyGuard, Depends(idempotency_guard)]


def get_orchestration_service(request: Request) -> OrchestrationService:
    service: OrchestrationService | None = getattr(request.app.state, "orchestration_service", None)
    if service is None:
        raise ServiceUnavailable("Orchestration engine is not configured")
    return service


OrchestrationServiceDep = Annotated[OrchestrationService, Depends(get_orchestration_service)]


def _reject_service_principal(principal: Principal) -> None:
    if principal.is_service:
        raise Forbidden(
            "Service tokens cannot call orchestration endpoints",
            details={"reason": "service_principal"},
        )


@router.post("/runs", response_model=OrchestrationRunCreated, status_code=202)
async def create_orchestration_run(
    payload: OrchestrationRunCreate,
    request: Request,
    principal: OrchestrationPrincipal,
    service: OrchestrationServiceDep,
    guard: GuardDep,
) -> OrchestrationRunCreated:
    _reject_service_principal(principal)
    created = await service.create_run(principal, payload, get_trace_id(request))
    await guard.complete(202, created.model_dump(by_alias=True, mode="json"))
    return created


@router.get("/runs", response_model=OrchestrationRunPage)
async def list_orchestration_runs(
    principal: OrchestrationPrincipal,
    service: OrchestrationServiceDep,
    page: PageDep,
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None, alias="createdFrom"),
    created_to: datetime | None = Query(default=None, alias="createdTo"),
) -> OrchestrationRunPage:
    _reject_service_principal(principal)
    return await service.list_runs(
        principal,
        page,
        status=status,
        q=q,
        created_from=created_from,
        created_to=created_to,
    )


@router.post("/runs/{run_id}/cancel", response_model=OrchestrationRunOut)
async def cancel_orchestration_run(
    run_id: UUID,
    request: Request,
    principal: OrchestrationPrincipal,
    service: OrchestrationServiceDep,
) -> OrchestrationRunOut:
    _reject_service_principal(principal)
    return await service.cancel_run(principal, run_id, get_trace_id(request))


@router.post("/runs/{run_id}/retry", response_model=OrchestrationRunCreated, status_code=202)
async def retry_orchestration_run(
    run_id: UUID,
    request: Request,
    principal: OrchestrationPrincipal,
    service: OrchestrationServiceDep,
    guard: GuardDep,
) -> OrchestrationRunCreated:
    _reject_service_principal(principal)
    created = await service.retry_run(principal, run_id, get_trace_id(request))
    await guard.complete(202, created.model_dump(by_alias=True, mode="json"))
    return created


@router.get("/runs/{run_id}", response_model=OrchestrationRunDetail)
async def get_orchestration_run(
    run_id: UUID,
    principal: OrchestrationPrincipal,
    service: OrchestrationServiceDep,
) -> OrchestrationRunDetail:
    _reject_service_principal(principal)
    return await service.get_run_detail(principal, run_id)


@router.get("/runs/{run_id}/status", response_model=OrchestrationRunOut)
async def get_orchestration_run_status(
    run_id: UUID,
    principal: OrchestrationPrincipal,
    service: OrchestrationServiceDep,
) -> OrchestrationRunOut:
    _reject_service_principal(principal)
    return await service.get_run(principal, run_id)
