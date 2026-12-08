"""HTTP routes for natural-language sales actions."""

from __future__ import annotations

import logging
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from redis.asyncio import Redis

from app.agents.sales.actions.schemas import (
    SalesActionCancelResponse,
    SalesActionConfirmResponse,
    SalesActionPlanRequest,
    SalesActionPlanResponse,
)
from app.agents.sales.actions.service import SalesActionService
from app.auth.deps import require_scopes
from app.common.audit import write_audit
from app.common.deps import get_redis
from app.common.errors import Forbidden, ServiceUnavailable, get_trace_id
from app.common.idempotency import IdempotencyGuard, idempotency_guard
from app.common.principal import Principal
from app.common.rate_limit import check_rate_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/agents/sales/actions", tags=["sales-actions"])

SalesPrincipal = Annotated[Principal, Depends(require_scopes("sales:rw"))]
RedisDep = Annotated[Redis, Depends(get_redis)]
GuardDep = Annotated[IdempotencyGuard, Depends(idempotency_guard)]


def require_interactive_principal(
    principal: SalesPrincipal,
) -> Principal:
    if principal.is_service:
        raise Forbidden("Service tokens cannot run interactive sales actions")
    return principal


InteractivePrincipal = Annotated[Principal, Depends(require_interactive_principal)]


def get_sales_action_service(request: Request) -> SalesActionService:
    service = getattr(request.app.state, "sales_action_service", None)
    if service is None:
        raise ServiceUnavailable("Sales action service is not configured")
    return cast(SalesActionService, service)


ServiceDep = Annotated[SalesActionService, Depends(get_sales_action_service)]


async def _audit(
    request: Request,
    principal: Principal,
    *,
    action: str,
    target_id: UUID | None,
    meta: dict[str, object],
    trace_id: str | None,
) -> None:
    factory = getattr(request.app.state, "uow_factory", None)
    if factory is None:
        return
    try:
        async with factory() as uow:
            write_audit(
                uow.session,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                action=action,
                target_type="sales_action",
                target_id=target_id,
                trace_id=trace_id,
                meta=meta,
            )
            await uow.commit()
    except Exception:  # pragma: no cover - audit is best-effort
        logger.warning("sales action audit failed", exc_info=True)


@router.post("/plan", response_model=SalesActionPlanResponse)
async def plan_action(
    payload: SalesActionPlanRequest,
    request: Request,
    principal: InteractivePrincipal,
    service: ServiceDep,
    redis: RedisDep,
) -> SalesActionPlanResponse:
    await check_rate_limit(
        redis,
        key=f"rl:sales_action:{principal.user_id}",
        limit=request.app.state.settings.sales_action_rate_limit_per_min,
        scope="sales_action",
    )
    result = await service.plan(principal, payload)
    await _audit(
        request,
        principal,
        action="sales.action.plan",
        target_id=result.pending_action_id,
        meta={
            "action": result.action,
            "status": result.status,
            "candidates": len(result.candidates),
        },
        trace_id=get_trace_id(request),
    )
    return result


@router.post(
    "/{action_id}/confirm",
    response_model=SalesActionConfirmResponse,
    status_code=201,
)
async def confirm_action(
    action_id: UUID,
    request: Request,
    principal: InteractivePrincipal,
    service: ServiceDep,
    guard: GuardDep,
) -> SalesActionConfirmResponse:
    result = await service.confirm(principal, action_id, trace_id=get_trace_id(request))
    await _audit(
        request,
        principal,
        action="sales.action.confirm",
        target_id=action_id,
        meta={
            "action": result.action,
            "entityId": str(result.entity.get("id") or ""),
        },
        trace_id=get_trace_id(request),
    )
    body = result.model_dump(by_alias=True, mode="json")
    await guard.complete(201, body)
    return result


@router.post("/{action_id}/cancel", response_model=SalesActionCancelResponse)
async def cancel_action(
    action_id: UUID,
    request: Request,
    principal: InteractivePrincipal,
    service: ServiceDep,
) -> SalesActionCancelResponse:
    await service.cancel(principal, action_id)
    await _audit(
        request,
        principal,
        action="sales.action.cancel",
        target_id=action_id,
        meta={},
        trace_id=get_trace_id(request),
    )
    return SalesActionCancelResponse()
