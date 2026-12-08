"""Redis-backed pending actions awaiting explicit user confirmation."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar
from uuid import UUID

from redis.asyncio import Redis

from app.common import metrics
from app.common.errors import ServiceUnavailable
from app.common.ids import new_uuid7
from app.common.redis_errors import REDIS_IO_ERRORS

T = TypeVar("T")


def _unavailable() -> ServiceUnavailable:
    return ServiceUnavailable(
        "Pending action store is unavailable",
        code="action_store_unavailable",
        details={"retryable": True},
        headers={"Retry-After": "1"},
    )


class PendingActionStore:
    def __init__(
        self,
        redis: Redis,
        ttl_seconds: int,
        *,
        timeout_seconds: float | None = None,
    ) -> None:
        self._redis = redis
        self._ttl_seconds = ttl_seconds
        self._timeout_seconds = timeout_seconds

    @staticmethod
    def _key(user_id: UUID, action_id: UUID) -> str:
        return f"sales:action:{user_id}:{action_id}"

    async def _call(self, op: str, awaitable: Awaitable[T]) -> T:
        try:
            if self._timeout_seconds is not None:
                return await asyncio.wait_for(awaitable, timeout=self._timeout_seconds)
            return await awaitable
        except REDIS_IO_ERRORS:
            metrics.REDIS_DEGRADED.labels(component="sales_action", op=op).inc()
            raise _unavailable() from None

    async def create(self, user_id: UUID, payload: dict[str, Any]) -> tuple[UUID, datetime]:
        action_id = new_uuid7()
        expires_at = datetime.now(UTC) + timedelta(seconds=self._ttl_seconds)
        body = {**payload, "createdAt": datetime.now(UTC).isoformat()}
        await self._call(
            "create",
            self._redis.set(
                self._key(user_id, action_id),
                json.dumps(body),
                ex=self._ttl_seconds,
            ),
        )
        return action_id, expires_at

    async def consume(self, user_id: UUID, action_id: UUID) -> dict[str, Any] | None:
        raw = await self._call("consume", self._redis.getdel(self._key(user_id, action_id)))
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    async def delete(self, user_id: UUID, action_id: UUID) -> bool:
        deleted = await self._call("delete", self._redis.delete(self._key(user_id, action_id)))
        return bool(deleted)
