"""Redis-backed idempotency guard for write endpoints."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
from collections.abc import AsyncIterator, Awaitable
from typing import Any, TypeVar
from uuid import UUID

from fastapi import Depends, Request
from redis.asyncio import Redis
from redis.exceptions import WatchError

from app.auth.deps import get_principal
from app.common import metrics
from app.common.deps import get_redis, get_settings_dep
from app.common.errors import IdempotencyInProgress, ServiceUnavailable
from app.common.principal import Principal
from app.common.redis_errors import REDIS_IO_ERRORS
from app.core.config import Settings

logger = logging.getLogger(__name__)
T = TypeVar("T")

RUNNING = "running"
DONE = "done"
TTL_SECONDS = 86400
LOCK_MS = 30_000


class CachedReplay(Exception):
    def __init__(self, status_code: int, body: dict[str, Any]) -> None:
        self.status_code = status_code
        self.body = body
        super().__init__("idempotent replay")


def _unavailable() -> ServiceUnavailable:
    return ServiceUnavailable(
        "Idempotency service is unavailable",
        code="idempotency_unavailable",
        details={"retryable": True},
        headers={"Retry-After": "1"},
    )


class IdempotencyGuard:
    def __init__(
        self,
        redis: Redis,
        user_id: UUID,
        key: str | None,
        *,
        scope: str = "",
        timeout_seconds: float | None = None,
    ) -> None:
        self._redis = redis
        self._user_id = user_id
        self._raw_key = key
        self._scope = scope
        self._key = f"idem:{user_id}:{key}" if key else None
        self._enabled = bool(key)
        self._timeout_seconds = timeout_seconds
        self._owner = secrets.token_hex(16)
        self._finished = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def storage_key(self) -> str | None:
        """Stable, globally unique key for database-level deduplication.

        Redis keys are scoped by user only, so the same client key used on two
        different routes intentionally replays the first response. Persisted
        task rows need a stricter identity: include user and route scope, and
        hash it to fit the 64-char column without leaking the raw header.
        """
        if not self._enabled or self._raw_key is None:
            return None
        material = f"{self._user_id}:{self._scope}:{self._raw_key}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    async def _call(self, op: str, awaitable: Awaitable[T]) -> T:
        try:
            if self._timeout_seconds is not None:
                return await asyncio.wait_for(awaitable, timeout=self._timeout_seconds)
            return await awaitable
        except REDIS_IO_ERRORS:
            metrics.REDIS_DEGRADED.labels(component="idempotency", op=op).inc()
            raise

    def _running_payload(self) -> str:
        return json.dumps({"s": RUNNING, "owner": self._owner})

    @staticmethod
    def _parse(raw: Any) -> dict[str, Any] | None:
        try:
            state = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return state if isinstance(state, dict) else None

    def _is_own_running(self, state: dict[str, Any] | None) -> bool:
        if not state:
            return False
        return state.get("s") == RUNNING and state.get("owner") == self._owner

    async def acquire(self) -> None:
        if self._key is None:
            return
        try:
            acquired = await self._call(
                "acquire",
                self._redis.set(self._key, self._running_payload(), nx=True, px=LOCK_MS),
            )
            if acquired:
                return
            raw = await self._call("acquire", self._redis.get(self._key))
            if raw is None:
                # The lock expired between SET NX and GET; retry once.
                acquired = await self._call(
                    "acquire",
                    self._redis.set(self._key, self._running_payload(), nx=True, px=LOCK_MS),
                )
                if acquired:
                    return
                raise IdempotencyInProgress(headers={"Retry-After": "1"})
            state = self._parse(raw)
            if state is None:
                raise IdempotencyInProgress(
                    details={"reason": "corrupt_state"},
                    headers={"Retry-After": "1"},
                )
            if state.get("s") == DONE:
                status = state.get("status")
                body = state.get("body")
                if isinstance(status, int) and isinstance(body, dict):
                    raise CachedReplay(status, body)
                raise IdempotencyInProgress(
                    details={"reason": "corrupt_state"},
                    headers={"Retry-After": "1"},
                )
            raise IdempotencyInProgress(headers={"Retry-After": "1"})
        except REDIS_IO_ERRORS:
            raise _unavailable() from None

    async def _set_done_if_owner(self, status_code: int, body: dict[str, Any]) -> None:
        assert self._key is not None
        async with self._redis.pipeline(transaction=True) as pipe:
            await pipe.watch(self._key)
            raw = await pipe.get(self._key)
            if not self._is_own_running(self._parse(raw)):
                await pipe.unwatch()  # type: ignore[no-untyped-call]
                return
            pipe.multi()  # type: ignore[no-untyped-call]
            pipe.set(
                self._key,
                json.dumps({"s": DONE, "status": status_code, "body": body}),
                ex=TTL_SECONDS,
            )
            await pipe.execute()

    async def _delete_if_owner(self) -> None:
        assert self._key is not None
        async with self._redis.pipeline(transaction=True) as pipe:
            await pipe.watch(self._key)
            raw = await pipe.get(self._key)
            if not self._is_own_running(self._parse(raw)):
                await pipe.unwatch()  # type: ignore[no-untyped-call]
                return
            pipe.multi()  # type: ignore[no-untyped-call]
            pipe.delete(self._key)
            await pipe.execute()

    async def complete(self, status_code: int, body: dict[str, Any]) -> dict[str, Any]:
        self._finished = True
        if self._key is None:
            return body
        try:
            await self._call("complete", self._set_done_if_owner(status_code, body))
        except WatchError:
            logger.warning("idempotency lock changed before completion; response not cached")
        except REDIS_IO_ERRORS:
            logger.warning("idempotency completion failed; response not cached", exc_info=True)
        except Exception:  # pragma: no cover - defensive
            logger.warning("idempotency completion failed unexpectedly", exc_info=True)
        return body

    async def abort(self) -> None:
        if self._key is None or self._finished:
            return
        try:
            await self._call("abort", self._delete_if_owner())
        except WatchError:
            logger.warning("idempotency lock changed before abort; leaving it untouched")
        except REDIS_IO_ERRORS:
            logger.warning("idempotency abort failed; lock will expire", exc_info=True)
        except Exception:  # pragma: no cover - defensive
            logger.warning("idempotency abort failed unexpectedly", exc_info=True)


async def idempotency_guard(
    request: Request,
    principal: Principal = Depends(get_principal),
    redis: Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings_dep),
) -> AsyncIterator[IdempotencyGuard]:
    route = request.scope.get("route")
    scope = str(getattr(route, "path", None) or request.url.path)
    guard = IdempotencyGuard(
        redis,
        principal.user_id,
        request.headers.get("Idempotency-Key"),
        scope=scope,
        timeout_seconds=settings.redis_operation_timeout_seconds,
    )
    await guard.acquire()
    try:
        yield guard
    except Exception:
        try:
            await guard.abort()
        except Exception:  # pragma: no cover - abort already swallows
            logger.warning("idempotency abort failed; preserving original error", exc_info=True)
        raise
