"""Sales agent HTTP routes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.agents.sales.deps import get_sales_service
from app.agents.sales.schemas import (
    CustomerCardCreate,
    CustomerCardOut,
    CustomerCardPage,
    CustomerCardUpdate,
    VisitPlanCreate,
    VisitPlanOut,
    VisitPlanPage,
    VisitPlanUpdate,
    VisitRecordCreate,
    VisitRecordOut,
    VisitRecordPage,
)
from app.agents.sales.service import SalesAgentService
from app.auth.deps import require_scopes
from app.common.errors import ValidationError, get_trace_id
from app.common.idempotency import IdempotencyGuard, idempotency_guard
from app.common.pagination import PageParams, page_params
from app.common.principal import Principal
from app.data_layer.registry import FilterSet

router = APIRouter(prefix="/api/v1/agents/sales", tags=["sales"])

SalesPrincipal = Annotated[Principal, Depends(require_scopes("sales:rw"))]
SalesService = Annotated[SalesAgentService, Depends(get_sales_service)]
PageDep = Annotated[PageParams, Depends(page_params)]
GuardDep = Annotated[IdempotencyGuard, Depends(idempotency_guard)]


def _card_filters(
    q: str | None,
    tag: str | None,
    created_from: datetime | None,
    created_to: datetime | None,
) -> FilterSet:
    ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
    if created_from or created_to:
        ranges["created_at"] = (created_from, created_to)
    return FilterSet(ranges=ranges, q=q, tag=tag)


def _visit_filters(
    customer_id: UUID | None,
    status: str | None,
    planned_from: datetime | None,
    planned_to: datetime | None,
) -> FilterSet:
    equals: dict[str, Any] = {}
    if customer_id is not None:
        equals["customer_id"] = customer_id
    if status is not None:
        equals["status"] = status
    ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
    if planned_from or planned_to:
        ranges["planned_at"] = (planned_from, planned_to)
    return FilterSet(equals=equals, ranges=ranges)


def _record_filters(
    customer_id: UUID | None,
    visited_from: datetime | None,
    visited_to: datetime | None,
) -> FilterSet:
    equals: dict[str, Any] = {}
    if customer_id is not None:
        equals["customer_id"] = customer_id
    ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
    if visited_from or visited_to:
        ranges["visited_at"] = (visited_from, visited_to)
    return FilterSet(equals=equals, ranges=ranges)


def _ensure_payload(data: dict[str, object]) -> None:
    if not data:
        raise ValidationError("No fields to update")


# ---------- customer cards ----------


@router.post("/cards", response_model=CustomerCardOut, status_code=201)
async def create_card(
    payload: CustomerCardCreate,
    request: Request,
    principal: SalesPrincipal,
    service: SalesService,
    guard: GuardDep,
) -> CustomerCardOut:
    data = payload.model_dump(exclude_none=True)
    result = await service.create_card(principal, data, get_trace_id(request))
    body = CustomerCardOut.model_validate(result)
    await guard.complete(201, body.model_dump(by_alias=True, mode="json"))
    return body


@router.get("/cards", response_model=CustomerCardPage)
async def list_cards(
    principal: SalesPrincipal,
    service: SalesService,
    page: PageDep,
    q: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None, alias="createdFrom"),
    created_to: datetime | None = Query(default=None, alias="createdTo"),
) -> CustomerCardPage:
    result = await service.list_cards(
        principal, page, _card_filters(q, tag, created_from, created_to)
    )
    return CustomerCardPage(
        items=[CustomerCardOut.model_validate(item) for item in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.get("/cards/{card_id}", response_model=CustomerCardOut)
async def get_card(
    card_id: UUID,
    principal: SalesPrincipal,
    service: SalesService,
) -> CustomerCardOut:
    return CustomerCardOut.model_validate(await service.get_card(principal, card_id))


@router.patch("/cards/{card_id}", response_model=CustomerCardOut)
async def update_card(
    card_id: UUID,
    payload: CustomerCardUpdate,
    request: Request,
    principal: SalesPrincipal,
    service: SalesService,
) -> CustomerCardOut:
    data = payload.model_dump(exclude_none=True)
    version = int(data.pop("version"))
    _ensure_payload(data)
    result = await service.update_card(principal, card_id, data, version, get_trace_id(request))
    return CustomerCardOut.model_validate(result)


# ---------- visit plans ----------


@router.post("/visits", response_model=VisitPlanOut, status_code=201)
async def create_visit(
    payload: VisitPlanCreate,
    request: Request,
    principal: SalesPrincipal,
    service: SalesService,
    guard: GuardDep,
) -> VisitPlanOut:
    data = payload.model_dump(exclude_none=True)
    result = await service.create_visit(principal, data, get_trace_id(request))
    body = VisitPlanOut.model_validate(result)
    await guard.complete(201, body.model_dump(by_alias=True, mode="json"))
    return body


@router.get("/visits", response_model=VisitPlanPage)
async def list_visits(
    principal: SalesPrincipal,
    service: SalesService,
    page: PageDep,
    customer_id: UUID | None = Query(default=None, alias="customerId"),
    status: str | None = Query(default=None),
    planned_from: datetime | None = Query(default=None, alias="plannedFrom"),
    planned_to: datetime | None = Query(default=None, alias="plannedTo"),
) -> VisitPlanPage:
    result = await service.list_visits(
        principal, page, _visit_filters(customer_id, status, planned_from, planned_to)
    )
    return VisitPlanPage(
        items=[VisitPlanOut.model_validate(item) for item in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.get("/visits/{visit_id}", response_model=VisitPlanOut)
async def get_visit(
    visit_id: UUID,
    principal: SalesPrincipal,
    service: SalesService,
) -> VisitPlanOut:
    return VisitPlanOut.model_validate(await service.get_visit(principal, visit_id))


@router.patch("/visits/{visit_id}", response_model=VisitPlanOut)
async def update_visit(
    visit_id: UUID,
    payload: VisitPlanUpdate,
    request: Request,
    principal: SalesPrincipal,
    service: SalesService,
) -> VisitPlanOut:
    data = payload.model_dump(exclude_none=True)
    version = int(data.pop("version"))
    _ensure_payload(data)
    result = await service.update_visit(principal, visit_id, data, version, get_trace_id(request))
    return VisitPlanOut.model_validate(result)


# ---------- visit records ----------


@router.post("/records", response_model=VisitRecordOut, status_code=201)
async def create_record(
    payload: VisitRecordCreate,
    request: Request,
    principal: SalesPrincipal,
    service: SalesService,
    guard: GuardDep,
) -> VisitRecordOut:
    data = payload.model_dump(exclude_none=True)
    result = await service.create_record(principal, data, get_trace_id(request))
    body = VisitRecordOut.model_validate(result)
    await guard.complete(201, body.model_dump(by_alias=True, mode="json"))
    return body


@router.get("/records", response_model=VisitRecordPage)
async def list_records(
    principal: SalesPrincipal,
    service: SalesService,
    page: PageDep,
    customer_id: UUID | None = Query(default=None, alias="customerId"),
    visited_from: datetime | None = Query(default=None, alias="visitedFrom"),
    visited_to: datetime | None = Query(default=None, alias="visitedTo"),
) -> VisitRecordPage:
    result = await service.list_records(
        principal, page, _record_filters(customer_id, visited_from, visited_to)
    )
    return VisitRecordPage(
        items=[VisitRecordOut.model_validate(item) for item in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )
