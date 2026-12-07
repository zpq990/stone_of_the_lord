"""Redis-backed ownership registry for aggregate SSE streams.

Aggregate dispatches have no ``agent_task`` row, so replay authorization uses a
small Redis Hash instead: it records the owner, the intent list and the initial
aggregate meta, plus the terminal frame once the merger finishes. The Hash
shares the task stream TTL and is deleted by Redis when it expires.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

_FIELD_TENANT = "tenant_id"
_FIELD_USER = "user_id"
_FIELD_INTENTS = "intents"
_FIELD_META = "meta"
_FIELD_STATUS = "status"
_FIELD_TERMINAL_EVENT = "terminal_event"
_FIELD_TERMINAL_DATA = "terminal_data"
_FIELD_UPDATED_AT = "updated_at"

_TERMINAL_STATUSES = frozenset({"completed", "partial", "failed"})
_FieldValue = bytes | bytearray | memoryview | str | int | float


def _as_text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _fields(raw: Mapping[Any, Any]) -> dict[str, Any]:
    """Normalize Redis field names for ``decode_responses`` and bytes clients."""
    return {_as_text(key): value for key, value in raw.items()}


def _loads(raw: Any) -> dict[str, Any]:
    try:
        parsed = json.loads(_as_text(raw))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


class AggregateStreamRegistry:
    """Ownership + terminal metadata for one aggregate stream."""

    def __init__(self, redis: Redis, *, ttl_seconds: int) -> None:
        self.redis = redis
        self.ttl_seconds = ttl_seconds

    @staticmethod
    def key(aggregate_id: UUID | str) -> str:
        return f"aggregate:stream:meta:v1:{aggregate_id}"

    async def register(
        self,
        aggregate_id: UUID | str,
        *,
        tenant_id: UUID | str,
        user_id: UUID | str,
        intents: Sequence[str],
        meta: Mapping[str, Any],
    ) -> None:
        key = self.key(aggregate_id)
        fields: dict[_FieldValue, _FieldValue] = {
            _FIELD_TENANT: str(tenant_id),
            _FIELD_USER: str(user_id),
            _FIELD_INTENTS: json.dumps(list(intents), ensure_ascii=False),
            _FIELD_META: json.dumps(dict(meta), ensure_ascii=False),
            _FIELD_STATUS: "running",
            _FIELD_UPDATED_AT: str(int(time.time())),
        }
        async with self.redis.pipeline(transaction=False) as pipe:
            pipe.hset(key, mapping=fields)
            pipe.expire(key, self.ttl_seconds)
            await pipe.execute()

    async def authorize(
        self,
        aggregate_id: UUID | str,
        *,
        tenant_id: UUID | str,
        user_id: UUID | str,
    ) -> dict[str, Any] | None:
        """Return the stored aggregate meta when the caller owns the stream."""
        fields = _fields(await self.redis.hgetall(self.key(aggregate_id)))
        if not fields:
            return None
        if _as_text(fields.get(_FIELD_TENANT, "")) != str(tenant_id):
            return None
        if _as_text(fields.get(_FIELD_USER, "")) != str(user_id):
            return None
        return _loads(fields.get(_FIELD_META))

    async def touch(self, aggregate_id: UUID | str) -> None:
        await self.redis.expire(self.key(aggregate_id), self.ttl_seconds)

    async def mark_terminal(
        self,
        aggregate_id: UUID | str,
        event: str,
        data: Mapping[str, Any],
    ) -> None:
        if event == "error":
            status = "failed"
        elif event == "done":
            candidate = str(data.get("status") or "completed")
            status = candidate if candidate in _TERMINAL_STATUSES else "completed"
        else:
            status = "completed"
        fields: dict[_FieldValue, _FieldValue] = {
            _FIELD_STATUS: status,
            _FIELD_TERMINAL_EVENT: event,
            _FIELD_TERMINAL_DATA: json.dumps(dict(data), ensure_ascii=False),
            _FIELD_UPDATED_AT: str(int(time.time())),
        }
        async with self.redis.pipeline(transaction=False) as pipe:
            pipe.hset(self.key(aggregate_id), mapping=fields)
            pipe.expire(self.key(aggregate_id), self.ttl_seconds)
            await pipe.execute()

    async def terminal(self, aggregate_id: UUID | str) -> tuple[str, dict[str, Any]] | None:
        """Return the recorded terminal frame, if the aggregate has finished."""
        fields = _fields(await self.redis.hgetall(self.key(aggregate_id)))
        event = _as_text(fields.get(_FIELD_TERMINAL_EVENT, ""))
        if not event:
            return None
        return event, _loads(fields.get(_FIELD_TERMINAL_DATA))
