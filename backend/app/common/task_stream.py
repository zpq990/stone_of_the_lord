"""Redis Stream backed task event log used for SSE replay across workers."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar
from uuid import UUID

from redis.asyncio import Redis

logger = logging.getLogger(__name__)
T = TypeVar("T")

_FIELD_EVENT = "event"
_FIELD_DATA = "data"
_FieldValue = bytes | bytearray | memoryview | str | int | float


@dataclass(frozen=True, slots=True)
class StoredEvent:
    event_id: str
    event: str
    data: dict[str, Any]


def _as_text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


class TaskStreamStore:
    """Append-only task SSE events kept in a bounded, expiring Redis Stream."""

    def __init__(
        self,
        redis: Redis,
        *,
        ttl_seconds: int,
        max_events: int,
        timeout_seconds: float | None = None,
    ) -> None:
        self.redis = redis
        self.ttl_seconds = ttl_seconds
        self.max_events = max_events
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def key(task_id: UUID | str) -> str:
        return f"task:stream:v1:{task_id}"

    async def _call(self, awaitable: Awaitable[T]) -> T:
        if self.timeout_seconds is not None:
            return await asyncio.wait_for(awaitable, timeout=self.timeout_seconds)
        return await awaitable

    async def append(
        self,
        task_id: UUID | str,
        event: str,
        data: Mapping[str, Any],
        *,
        refresh_ttl: bool = False,
    ) -> str:
        """Append one event and return its Redis Stream ID (usable as SSE ``id``)."""
        key = self.key(task_id)
        fields: dict[_FieldValue, _FieldValue] = {
            _FIELD_EVENT: event,
            _FIELD_DATA: json.dumps(data, ensure_ascii=False, separators=(",", ":")),
        }

        async def _execute() -> list[Any]:
            # MULTI/EXEC keeps the stream and its TTL in one atomic unit. EXPIRE NX
            # heals legacy keys without a TTL; refresh_ttl extends an active stream.
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.xadd(key, fields, maxlen=self.max_events, approximate=True)
                pipe.expire(key, self.ttl_seconds, nx=True)
                if refresh_ttl:
                    pipe.expire(key, self.ttl_seconds)
                return await pipe.execute()

        result = await self._call(_execute())
        return _as_text(result[0])

    async def read(
        self,
        task_id: UUID | str,
        *,
        after: str = "0-0",
        count: int = 200,
        block_ms: int | None = 1000,
    ) -> list[StoredEvent]:
        """Read events strictly after ``after``; ``block_ms <= 0`` is non-blocking."""
        key = self.key(task_id)
        block = block_ms if block_ms is not None and block_ms > 0 else None
        timeout = None
        if self.timeout_seconds is not None:
            timeout = self.timeout_seconds + (block / 1000 if block is not None else 0)
        if timeout is not None:
            raw = await asyncio.wait_for(
                self.redis.xread({key: after}, count=count, block=block),
                timeout=timeout,
            )
        else:
            raw = await self.redis.xread({key: after}, count=count, block=block)
        if not raw:
            return []

        streams: list[Any] = list(raw.values()) if isinstance(raw, dict) else list(raw)
        events: list[StoredEvent] = []
        for _name, entries in streams:
            for entry_id, raw_fields in entries:
                fields = raw_fields or {}
                raw_event = fields.get(_FIELD_EVENT, fields.get(b"event", ""))
                raw_data = fields.get(_FIELD_DATA, fields.get(b"data", "{}"))
                try:
                    parsed = json.loads(_as_text(raw_data))
                except (TypeError, ValueError):
                    logger.warning(
                        "discarding malformed task stream event",
                        extra={"event_id": _as_text(entry_id)},
                    )
                    continue
                if not isinstance(parsed, dict):
                    continue
                events.append(
                    StoredEvent(
                        event_id=_as_text(entry_id),
                        event=_as_text(raw_event),
                        data=parsed,
                    )
                )
        return events

    async def has_events(self, task_id: UUID | str) -> bool:
        return int(await self._call(self.redis.xlen(self.key(task_id)))) > 0
