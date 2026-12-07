"""Redis-backed cooperative cancellation signals shared across workers."""

from __future__ import annotations

from uuid import UUID

from redis.asyncio import Redis

_CANCEL_VALUE = "1"


class CancellationStore:
    """A small expiring marker read by the worker that owns a running task.

    The key is keyed by ``agent_task.id``. Video jobs resolve their task id via
    ``video_task.agent_task_id``; generation tasks use it directly. The owner
    polls the marker and cancels its local producer/ffmpeg task, then writes the
    terminal DB state with its own lease fencing.
    """

    def __init__(self, redis: Redis, *, ttl_seconds: int) -> None:
        self.redis = redis
        self.ttl_seconds = ttl_seconds

    @staticmethod
    def key(task_id: UUID | str) -> str:
        return f"task:cancel:v1:{task_id}"

    async def request(self, task_id: UUID | str) -> None:
        await self.redis.set(self.key(task_id), _CANCEL_VALUE, ex=self.ttl_seconds)

    async def requested(self, task_id: UUID | str) -> bool:
        return bool(await self.redis.exists(self.key(task_id)))

    async def clear(self, task_id: UUID | str) -> None:
        await self.redis.delete(self.key(task_id))
