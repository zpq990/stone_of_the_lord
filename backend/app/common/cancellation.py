"""Redis-backed cooperative cancellation signals shared across workers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar
from uuid import UUID

from redis.asyncio import Redis

from app.common import metrics
from app.common.errors import ServiceUnavailable
from app.common.redis_errors import REDIS_IO_ERRORS

_CANCEL_VALUE = "1"
T = TypeVar("T")


class CancellationStore:
    """A small expiring marker read by the worker that owns a running task.

    The key is keyed by ``agent_task.id``. Video jobs resolve their task id via
    ``video_task.agent_task_id``; generation tasks use it directly. The owner
    polls the marker and cancels its local producer/ffmpeg task, then writes the
    terminal DB state with its own lease fencing.
    """

    def __init__(
        self,
        redis: Redis,
        *,
        ttl_seconds: int,
        timeout_seconds: float | None = None,
    ) -> None:
        self.redis = redis
        self.ttl_seconds = ttl_seconds
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def key(task_id: UUID | str) -> str:
        return f"task:cancel:v1:{task_id}"

    async def _call(self, awaitable: Awaitable[T]) -> T:
        if self.timeout_seconds is not None:
            return await asyncio.wait_for(awaitable, timeout=self.timeout_seconds)
        return await awaitable

    async def request(self, task_id: UUID | str) -> None:
        try:
            await self._call(self.redis.set(self.key(task_id), _CANCEL_VALUE, ex=self.ttl_seconds))
        except REDIS_IO_ERRORS:
            metrics.REDIS_DEGRADED.labels(component="cancellation", op="request").inc()
            raise ServiceUnavailable(
                "Cancellation service is unavailable",
                code="cancellation_unavailable",
                details={"retryable": True},
                headers={"Retry-After": "1"},
            ) from None

    async def requested(self, task_id: UUID | str) -> bool:
        return bool(await self._call(self.redis.exists(self.key(task_id))))

    async def clear(self, task_id: UUID | str) -> None:
        await self._call(self.redis.delete(self.key(task_id)))
