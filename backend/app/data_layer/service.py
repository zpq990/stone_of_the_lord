"""Data layer service: the single write entry point for business data."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy import inspect

from app.common.audit import write_audit
from app.common.errors import ValidationError
from app.common.ids import new_uuid7
from app.common.pagination import PageParams
from app.core.clock import Clock
from app.data_layer.models.ops import EventLog
from app.data_layer.registry import (
    EntitySpec,
    FilterSet,
    get_spec,
    serialize_model,
)
from app.data_layer.repository import Repository
from app.data_layer.types import PageResult
from app.db.uow import UowFactory
from app.messaging.bus import EventBus
from app.messaging.events import Event

_SYSTEM_COLUMNS = {
    "id",
    "tenant_id",
    "user_id",
    "created_at",
    "updated_at",
    "version",
    "owner_id",
    "lease_expires_at",
    "heartbeat_at",
}
_ALLOWED_SYSTEM_FIELDS = {"owner_id", "lease_expires_at", "heartbeat_at"}


class DataLayerService:
    def __init__(
        self,
        uow_factory: UowFactory,
        event_bus: EventBus,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_bus = event_bus
        self._clock = clock

    def _check_fields(
        self,
        spec: EntitySpec,
        data: dict[str, Any],
        *,
        update: bool,
        allow_system_fields: bool = False,
    ) -> None:
        all_columns = {attr.key for attr in inspect(spec.model).mapper.column_attrs}
        blocked = _SYSTEM_COLUMNS - (_ALLOWED_SYSTEM_FIELDS if allow_system_fields else set())
        allowed = all_columns - blocked
        unknown = set(data) - allowed
        if unknown:
            raise ValidationError(
                "Unknown fields",
                details={"fields": sorted(unknown)},
            )
        if not update and not data:
            raise ValidationError("Empty payload")

    def _event(
        self,
        spec: EntitySpec,
        instance: Any,
        *,
        event_type: str,
        trace_id: str | None,
    ) -> Event:
        version = int(getattr(instance, "version", 1) or 1)
        payload = jsonable_encoder(serialize_model(instance))
        return Event(
            event_id=new_uuid7(),
            event_type=event_type,
            aggregate_type=spec.name,
            aggregate_id=instance.id,
            tenant_id=instance.tenant_id,
            user_id=instance.user_id,
            version=version,
            occurred_at=self._clock.now(),
            trace_id=trace_id,
            payload=payload,
        )

    def _record_event(
        self,
        session: Any,
        event: Event,
    ) -> None:
        session.add(
            EventLog(
                event_id=event.event_id,
                tenant_id=event.tenant_id,
                aggregate_type=event.aggregate_type,
                aggregate_id=event.aggregate_id,
                event_type=event.event_type,
                payload=event.to_dict()["payload"],
                version=event.version,
                occurred_at=event.occurred_at,
            )
        )

    async def create(
        self,
        entity: str,
        tenant_id: UUID,
        user_id: UUID,
        data: dict[str, Any],
        *,
        trace_id: str | None = None,
        actor_type: str = "user",
        allow_system_fields: bool = False,
    ) -> dict[str, Any]:
        spec = get_spec(entity)
        self._check_fields(
            spec,
            data,
            update=False,
            allow_system_fields=allow_system_fields,
        )
        async with self._uow_factory() as uow:
            repository = Repository(uow.session)
            instance = await repository.create(
                spec, {**data, "tenant_id": tenant_id, "user_id": user_id}
            )
            event = self._event(spec, instance, event_type=spec.create_event, trace_id=trace_id)
            self._record_event(uow.session, event)
            write_audit(
                uow.session,
                tenant_id=tenant_id,
                user_id=user_id,
                action="data.write",
                actor_type=actor_type,
                target_type=spec.name,
                target_id=instance.id,
                trace_id=trace_id,
                meta={"event": spec.create_event},
            )

            async def publish(ev: Event = event) -> None:
                await self._event_bus.publish(ev)

            uow.on_commit(publish)
            result = cast(dict[str, Any], jsonable_encoder(serialize_model(instance)))
            await uow.commit()
        return result

    async def update(
        self,
        entity: str,
        entity_id: UUID,
        tenant_id: UUID,
        user_id: UUID,
        data: dict[str, Any],
        *,
        version: int | None = None,
        trace_id: str | None = None,
        actor_type: str = "user",
        audit: bool = True,
        publish_event: bool = True,
        allow_system_fields: bool = False,
        expected: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        spec = get_spec(entity)
        self._check_fields(
            spec,
            data,
            update=True,
            allow_system_fields=allow_system_fields,
        )
        event_type = spec.update_event
        if spec.name == "visit_plan" and "status" in data:
            event_type = "visit_plan.status_changed"
        elif spec.name == "video_task" and data.get("status") == "completed":
            event_type = "video_task.completed"
        elif spec.name == "orchestration_run" and data.get("status") == "completed":
            event_type = "orchestration_run.completed"
        async with self._uow_factory() as uow:
            repository = Repository(uow.session)
            instance = await repository.update(
                spec,
                entity_id,
                tenant_id,
                user_id,
                data,
                version,
                expected=expected,
            )
            event: Event | None = None
            if publish_event:
                event = self._event(spec, instance, event_type=event_type, trace_id=trace_id)
                self._record_event(uow.session, event)
            if audit:
                write_audit(
                    uow.session,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    action="data.update",
                    actor_type=actor_type,
                    target_type=spec.name,
                    target_id=instance.id,
                    trace_id=trace_id,
                    meta={"event": event_type},
                )

            if event is not None:

                async def publish(ev: Event = event) -> None:
                    await self._event_bus.publish(ev)

                uow.on_commit(publish)
            result = cast(dict[str, Any], jsonable_encoder(serialize_model(instance)))
            await uow.commit()
        return result

    async def get(
        self,
        entity: str,
        entity_id: UUID,
        tenant_id: UUID,
        user_id: UUID,
    ) -> dict[str, Any]:
        spec = get_spec(entity)
        async with self._uow_factory() as uow:
            repository = Repository(uow.session)
            instance = await repository.get(spec, entity_id, tenant_id, user_id)
            return cast(dict[str, Any], jsonable_encoder(serialize_model(instance)))

    async def material_bytes_used(
        self,
        tenant_id: UUID,
        user_id: UUID,
        *,
        source: str | None = None,
    ) -> int:
        spec = get_spec("material")
        async with self._uow_factory() as uow:
            repository = Repository(uow.session)
            return await repository.sum_size_bytes(spec, tenant_id, user_id, source=source)

    async def list(
        self,
        entity: str,
        tenant_id: UUID,
        user_id: UUID,
        page: PageParams,
        filters: FilterSet | None = None,
    ) -> PageResult:
        spec = get_spec(entity)
        async with self._uow_factory() as uow:
            repository = Repository(uow.session)
            result = await repository.list(spec, tenant_id, user_id, page, filters or FilterSet())
            return PageResult(
                items=[cast(dict[str, Any], jsonable_encoder(item)) for item in result.items],
                next_cursor=result.next_cursor,
                has_more=result.has_more,
            )
