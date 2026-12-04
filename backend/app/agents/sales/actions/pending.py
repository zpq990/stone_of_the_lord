"""Redis-backed pending actions awaiting explicit user confirmation."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from app.common.ids import new_uuid7


class PendingActionStore:
    def __init__(self, redis: Redis, ttl_seconds: int) -> None:
        self._redis = redis
        self._ttl_seconds = ttl_seconds

    @staticmethod
    def _key(user_id: UUID, action_id: UUID) -> str:
        return f"sales:action:{user_id}:{action_id}"

    async def create(
        self, user_id: UUID, payload: dict[str, Any]
    ) -> tuple[UUID, datetime]:
        action_id = new_uuid7()
        expires_at = datetime.now(UTC) + timedelta(seconds=self._ttl_seconds)
        body = {**payload, "createdAt": datetime.now(UTC).isoformat()}
        await self._redis.set(
            self._key(user_id, action_id),
            json.dumps(body),
            ex=self._ttl_seconds,
        )
        return action_id, expires_at

    async def consume(self, user_id: UUID, action_id: UUID) -> dict[str, Any] | None:
        raw = await self._redis.getdel(self._key(user_id, action_id))
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    async def delete(self, user_id: UUID, action_id: UUID) -> bool:
        deleted = await self._redis.delete(self._key(user_id, action_id))
        return bool(deleted)
