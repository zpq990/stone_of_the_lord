"""Generic repository with user isolation, keyset pagination and optimistic locking."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import metrics
from app.common.errors import LeaseLost, NotFound, ValidationError, VersionConflict
from app.common.pagination import PageParams, decode_cursor, encode_cursor
from app.data_layer.registry import EntitySpec, FilterSet, serialize_model
from app.data_layer.types import PageResult


def _escape_like(value: str) -> str:
    """Escape LIKE wildcards so user input is matched literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class Repository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _owned(self, spec: EntitySpec, tenant_id: UUID, user_id: UUID) -> Select[Any]:
        model = spec.model
        return select(model).where(
            model.tenant_id == tenant_id,
            model.user_id == user_id,
        )

    async def create(self, spec: EntitySpec, data: dict[str, Any]) -> Any:
        instance = spec.model(**data)
        self.session.add(instance)
        await self.session.flush()
        await self.session.refresh(instance)
        return instance

    async def get(
        self,
        spec: EntitySpec,
        entity_id: UUID,
        tenant_id: UUID,
        user_id: UUID,
    ) -> Any:
        stmt = self._owned(spec, tenant_id, user_id).where(spec.model.id == entity_id)
        instance = (await self.session.execute(stmt)).scalar_one_or_none()
        if instance is None:
            raise NotFound(f"{spec.name} not found")
        return instance

    async def update(
        self,
        spec: EntitySpec,
        entity_id: UUID,
        tenant_id: UUID,
        user_id: UUID,
        data: dict[str, Any],
        version: int | None,
        expected: Mapping[str, Any] | None = None,
    ) -> Any:
        model = spec.model
        if expected and spec.versioned:
            raise ValidationError("expected conditions are not supported for versioned entities")
        if expected:
            columns = set(model.__table__.columns.keys())
            unknown = set(expected) - columns
            if unknown:
                raise ValidationError(
                    "Unknown expected fields",
                    details={"fields": sorted(unknown)},
                )
        if spec.versioned:
            if version is None:
                raise ValidationError(
                    "version is required for this entity",
                    details={"version": "required"},
                )
            stmt = (
                update(model)
                .where(
                    model.id == entity_id,
                    model.tenant_id == tenant_id,
                    model.user_id == user_id,
                    model.version == version,
                )
                .values(**data, version=version + 1)
                .returning(model)
            )
            instance = (await self.session.execute(stmt)).scalar_one_or_none()
            if instance is not None:
                return instance
            # Distinguish missing from stale version.
            existing = (
                await self.session.execute(
                    select(model.id).where(
                        model.id == entity_id,
                        model.tenant_id == tenant_id,
                        model.user_id == user_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                raise NotFound(f"{spec.name} not found")
            raise VersionConflict("Resource was modified; refresh and retry")

        conditions = [
            model.id == entity_id,
            model.tenant_id == tenant_id,
            model.user_id == user_id,
        ]
        for field, value in (expected or {}).items():
            column = getattr(model, field)
            if isinstance(value, (tuple, list, set, frozenset)):
                conditions.append(column.in_(value))
            else:
                conditions.append(column == value)
        stmt = update(model).where(*conditions).values(**data).returning(model)
        instance = (await self.session.execute(stmt)).scalar_one_or_none()
        if instance is None:
            if expected:
                existing = (
                    await self.session.execute(
                        select(model.id).where(
                            model.id == entity_id,
                            model.tenant_id == tenant_id,
                            model.user_id == user_id,
                        )
                    )
                ).scalar_one_or_none()
                if existing is None:
                    raise NotFound(f"{spec.name} not found")
                metrics.TASK_LEASE_LOST.labels(entity=spec.name).inc()
                raise LeaseLost()
            raise NotFound(f"{spec.name} not found")
        return instance

    async def sum_size_bytes(
        self,
        spec: EntitySpec,
        tenant_id: UUID,
        user_id: UUID,
        *,
        source: str | None = None,
    ) -> int:
        """Sum stored bytes for a user's rows, optionally filtered by source."""
        model = spec.model
        stmt = select(func.coalesce(func.sum(model.size_bytes), 0)).where(
            model.tenant_id == tenant_id,
            model.user_id == user_id,
        )
        if source is not None:
            stmt = stmt.where(model.source == source)
        value = (await self.session.execute(stmt)).scalar_one()
        return int(value or 0)

    async def list(
        self,
        spec: EntitySpec,
        tenant_id: UUID,
        user_id: UUID,
        page: PageParams,
        filters: FilterSet,
    ) -> PageResult:
        model = spec.model
        stmt = self._owned(spec, tenant_id, user_id)

        for column_name, value in filters.equals.items():
            if column_name not in spec.filterable:
                raise ValidationError(
                    "Unsupported filter",
                    details={"filter": column_name},
                )
            stmt = stmt.where(getattr(model, column_name) == value)

        for column_name, (start, end) in filters.ranges.items():
            if column_name not in spec.rangeable:
                raise ValidationError(
                    "Unsupported range filter",
                    details={"filter": column_name},
                )
            column = getattr(model, column_name)
            if start is not None:
                stmt = stmt.where(column >= start)
            if end is not None:
                stmt = stmt.where(column <= end)

        if filters.q:
            if not spec.searchable:
                raise ValidationError(
                    "Free-text search is not supported for this entity",
                    details={"q": "unsupported"},
                )
            pattern = f"%{_escape_like(filters.q.lower())}%"
            stmt = stmt.where(
                or_(
                    *(
                        func.lower(getattr(model, name)).like(pattern, escape="\\")
                        for name in spec.searchable
                    )
                )
            )

        if filters.tag:
            if not spec.has_tags:
                raise ValidationError("Tag filter is not supported", details={"tag": "unsupported"})
            stmt = stmt.where(model.tags.contains([filters.tag]))

        if page.cursor:
            cursor_created, cursor_id = decode_cursor(page.cursor)
            if page.descending:
                stmt = stmt.where(tuple_(model.created_at, model.id) < (cursor_created, cursor_id))
            else:
                stmt = stmt.where(tuple_(model.created_at, model.id) > (cursor_created, cursor_id))

        if page.descending:
            stmt = stmt.order_by(model.created_at.desc(), model.id.desc())
        else:
            stmt = stmt.order_by(model.created_at.asc(), model.id.asc())

        stmt = stmt.limit(page.limit + 1)
        rows = list((await self.session.execute(stmt)).scalars().all())
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        items = [serialize_model(row) for row in rows]
        next_cursor = None
        if has_more and rows:
            last = rows[-1]
            next_cursor = encode_cursor(last.created_at, last.id)
        return PageResult(items=items, next_cursor=next_cursor, has_more=has_more)


__all__ = ["Repository"]
