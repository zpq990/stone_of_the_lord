"""Redis-backed idempotency guard for write endpoints."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from fastapi import Depends, Request
from redis.asyncio import Redis

from app.auth.deps import get_principal
from app.common.deps import get_redis
from app.common.errors import IdempotencyInProgress
from app.common.principal import Principal

RUNNING = "running"
DONE = "done"
TTL_SECONDS = 86400
LOCK_MS = 30_000


class CachedReplay(Exception):
    def __init__(self, status_code: int, body: dict[str, Any]) -> None:
        self.status_code = status_code
        self.body = body
        super().__init__("idempotent replay")


class IdempotencyGuard:
    def __init__(self, redis: Redis, user_id: UUID, key: str | None) -> None:
        self._redis = redis
        self._key = f"idem:{user_id}:{key}" if key else None
        self._enabled = bool(key)

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def acquire(self) -> None:
        if self._key is None:
            return
        acquired = await self._redis.set(self._key, json.dumps({"s": RUNNING}), nx=True, px=LOCK_MS)
        if acquired:
            return
        raw = await self._redis.get(self._key)
        if raw is None:
            # The lock expired between SET NX and GET; retry once.
            acquired = await self._redis.set(
                self._key, json.dumps({"s": RUNNING}), nx=True, px=LOCK_MS
            )
            if acquired:
                return
            raise IdempotencyInProgress()
        try:
            state = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise IdempotencyInProgress() from exc
        if state.get("s") == DONE:
            raise CachedReplay(int(state["status"]), state["body"])
        raise IdempotencyInProgress()

    async def complete(self, status_code: int, body: dict[str, Any]) -> dict[str, Any]:
        if self._key is not None:
            await self._redis.set(
                self._key,
                json.dumps({"s": DONE, "status": status_code, "body": body}),
                ex=TTL_SECONDS,
            )
        return body

    async def abort(self) -> None:
        if self._key is not None:
            await self._redis.delete(self._key)


async def idempotency_guard(
    request: Request,
    principal: Principal = Depends(get_principal),
    redis: Redis = Depends(get_redis),
) -> AsyncIterator[IdempotencyGuard]:
    guard = IdempotencyGuard(redis, principal.user_id, request.headers.get("Idempotency-Key"))
    await guard.acquire()
    try:
        yield guard
    except Exception:
        await guard.abort()
        raise
