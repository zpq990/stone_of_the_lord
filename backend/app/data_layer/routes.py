"""Internal data-layer HTTP routes (service-to-service)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request
from pydantic import Field

from app.auth.deps import get_user_context, require_service_jwt
from app.common.casing import camelize
from app.common.errors import ValidationError, get_trace_id
from app.common.pagination import PageParams, page_params
from app.common.schemas import CamelModel
from app.data_layer.deps import get_data_layer
from app.data_layer.registry import FilterSet, get_spec
from app.data_layer.service import DataLayerService

router = APIRouter(prefix="/internal/data", tags=["internal"])


class SearchRequest(CamelModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = None
    tag: str | None = None


def _parse_datetime(raw: str) -> datetime:
    try:
        value = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError("Invalid datetime", details={"value": raw}) from exc
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value


def _parse_filters(request: Request, entity: str) -> FilterSet:
    spec = get_spec(entity)
    equals: dict[str, Any] = {}
    for name in spec.filterable:
        raw = request.query_params.get(name)
        if raw is None:
            continue
        if name.endswith("_id"):
            try:
                equals[name] = UUID(raw)
            except ValueError as exc:
                raise ValidationError("Invalid filter value", details={"filter": name}) from exc
        else:
            equals[name] = raw

    ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
    for name in spec.rangeable:
        start_raw = request.query_params.get(f"{name}_from")
        end_raw = request.query_params.get(f"{name}_to")
        if start_raw or end_raw:
            ranges[name] = (
                _parse_datetime(start_raw) if start_raw else None,
                _parse_datetime(end_raw) if end_raw else None,
            )

    return FilterSet(
        equals=equals,
        ranges=ranges,
        q=request.query_params.get("q"),
        tag=request.query_params.get("tag"),
    )


@router.post("/{entity}", status_code=201)
async def create_entity(
    entity: str,
    request: Request,
    payload: Annotated[dict[str, Any], Body(...)],
    _principal: Annotated[object, Depends(require_service_jwt)],
    context: Annotated[tuple[UUID, UUID], Depends(get_user_context)],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
) -> dict[str, Any]:
    user_id, tenant_id = context
    result = await service.create(
        entity,
        tenant_id,
        user_id,
        payload,
        trace_id=get_trace_id(request),
        actor_type="service",
    )
    return {"id": str(result["id"]), "version": int(result.get("version", 1))}


@router.post("/{entity}/search")
async def search_entity(
    entity: str,
    payload: SearchRequest,
    _principal: Annotated[object, Depends(require_service_jwt)],
    context: Annotated[tuple[UUID, UUID], Depends(get_user_context)],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
) -> dict[str, Any]:
    """Keyword search over an entity's configured searchable fields."""
    spec = get_spec(entity)
    if not spec.searchable:
        raise ValidationError(
            "Free-text search is not supported for this entity",
            details={"entity": entity},
        )

    user_id, tenant_id = context
    result = await service.list(
        entity,
        tenant_id,
        user_id,
        PageParams(limit=payload.limit, cursor=payload.cursor),
        FilterSet(
            q=payload.query,
            tag=payload.tag if entity == "customer_card" else None,
        ),
    )
    return {
        "items": [camelize(item) for item in result.items],
        "nextCursor": result.next_cursor,
        "hasMore": result.has_more,
    }


@router.get("/{entity}")
async def list_entities(
    entity: str,
    request: Request,
    page: Annotated[PageParams, Depends(page_params)],
    _principal: Annotated[object, Depends(require_service_jwt)],
    context: Annotated[tuple[UUID, UUID], Depends(get_user_context)],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
) -> dict[str, Any]:
    user_id, tenant_id = context
    result = await service.list(
        entity,
        tenant_id,
        user_id,
        page,
        _parse_filters(request, entity),
    )
    return {
        "items": [camelize(item) for item in result.items],
        "nextCursor": result.next_cursor,
        "hasMore": result.has_more,
    }


@router.get("/{entity}/{entity_id}")
async def get_entity(
    entity: str,
    entity_id: UUID,
    _principal: Annotated[object, Depends(require_service_jwt)],
    context: Annotated[tuple[UUID, UUID], Depends(get_user_context)],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
) -> dict[str, Any]:
    user_id, tenant_id = context
    result = await service.get(entity, entity_id, tenant_id, user_id)
    return cast(dict[str, Any], camelize(result))


@router.patch("/{entity}/{entity_id}")
async def update_entity(
    entity: str,
    entity_id: UUID,
    request: Request,
    payload: Annotated[dict[str, Any], Body(...)],
    _principal: Annotated[object, Depends(require_service_jwt)],
    context: Annotated[tuple[UUID, UUID], Depends(get_user_context)],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
) -> dict[str, Any]:
    user_id, tenant_id = context
    version = payload.pop("version", None)
    if version is not None and not isinstance(version, int):
        raise ValidationError("version must be an integer", details={"version": "invalid"})
    result = await service.update(
        entity,
        entity_id,
        tenant_id,
        user_id,
        payload,
        version=version,
        trace_id=get_trace_id(request),
        actor_type="service",
    )
    return cast(dict[str, Any], camelize(result))
