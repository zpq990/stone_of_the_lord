"""Sales agent service: thin mapping onto the data layer."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.common.errors import ValidationError
from app.common.pagination import PageParams
from app.common.principal import Principal
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService
from app.data_layer.types import PageResult


class SalesAgentService:
    def __init__(self, data_layer: DataLayerService) -> None:
        self._data_layer = data_layer

    async def create_card(
        self, principal: Principal, data: dict[str, Any], trace_id: str | None
    ) -> dict[str, Any]:
        return await self._data_layer.create(
            "customer_card", principal.tenant_id, principal.user_id, data, trace_id=trace_id
        )

    async def list_cards(
        self, principal: Principal, page: PageParams, filters: FilterSet
    ) -> PageResult:
        return await self._data_layer.list(
            "customer_card", principal.tenant_id, principal.user_id, page, filters
        )

    async def get_card(self, principal: Principal, card_id: UUID) -> dict[str, Any]:
        return await self._data_layer.get(
            "customer_card", card_id, principal.tenant_id, principal.user_id
        )

    async def update_card(
        self,
        principal: Principal,
        card_id: UUID,
        data: dict[str, Any],
        version: int,
        trace_id: str | None,
    ) -> dict[str, Any]:
        return await self._data_layer.update(
            "customer_card",
            card_id,
            principal.tenant_id,
            principal.user_id,
            data,
            version=version,
            trace_id=trace_id,
        )

    async def create_visit(
        self, principal: Principal, data: dict[str, Any], trace_id: str | None
    ) -> dict[str, Any]:
        customer_id = data.get("customer_id")
        if customer_id is None:
            raise ValidationError("customerId is required")
        await self.get_card(principal, customer_id)
        return await self._data_layer.create(
            "visit_plan", principal.tenant_id, principal.user_id, data, trace_id=trace_id
        )

    async def list_visits(
        self, principal: Principal, page: PageParams, filters: FilterSet
    ) -> PageResult:
        return await self._data_layer.list(
            "visit_plan", principal.tenant_id, principal.user_id, page, filters
        )

    async def get_visit(self, principal: Principal, visit_id: UUID) -> dict[str, Any]:
        return await self._data_layer.get(
            "visit_plan", visit_id, principal.tenant_id, principal.user_id
        )

    async def update_visit(
        self,
        principal: Principal,
        visit_id: UUID,
        data: dict[str, Any],
        version: int,
        trace_id: str | None,
    ) -> dict[str, Any]:
        return await self._data_layer.update(
            "visit_plan",
            visit_id,
            principal.tenant_id,
            principal.user_id,
            data,
            version=version,
            trace_id=trace_id,
        )

    async def create_record(
        self, principal: Principal, data: dict[str, Any], trace_id: str | None
    ) -> dict[str, Any]:
        customer_id = data.get("customer_id")
        if customer_id is None:
            raise ValidationError("customerId is required")
        await self.get_card(principal, customer_id)
        plan_id = data.get("plan_id")
        if plan_id is not None:
            visit = await self.get_visit(principal, plan_id)
            if str(visit.get("customer_id")) != str(customer_id):
                raise ValidationError("planId does not belong to customerId")
        return await self._data_layer.create(
            "visit_record", principal.tenant_id, principal.user_id, data, trace_id=trace_id
        )

    async def list_records(
        self, principal: Principal, page: PageParams, filters: FilterSet
    ) -> PageResult:
        return await self._data_layer.list(
            "visit_record", principal.tenant_id, principal.user_id, page, filters
        )
