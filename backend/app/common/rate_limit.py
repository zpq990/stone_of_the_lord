"""Redis fixed-window rate limiting."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Literal

from redis.asyncio import Redis

from app.common import metrics
from app.common.errors import RateLimited, ServiceUnavailable

logger = logging.getLogger(__name__)

FailurePolicy = Literal["fail_open", "fail_closed"]

_WARNING_INTERVAL_SECONDS = 60.0
_last_warning: dict[tuple[str, FailurePolicy], float] = {}


def _warn_redis_failure(scope: str, policy: FailurePolicy) -> None:
    now = time.monotonic()
    key = (scope, policy)
    if now - _last_warning.get(key, 0.0) < _WARNING_INTERVAL_SECONDS:
        return
    _last_warning[key] = now
    logger.warning(
        "rate limiter Redis failure (scope=%s, policy=%s)",
        scope,
        policy,
        exc_info=True,
    )


async def _incr_with_ttl(
    redis: Redis,
    *,
    key: str,
    window_seconds: int,
    timeout_seconds: float | None,
) -> tuple[int, int]:
    """Increment the fixed window and ensure it always has a TTL.

    ``MULTI/EXEC`` keeps INCR, EXPIRE NX and TTL atomic. ``EXPIRE NX`` only
    repairs a missing TTL (including keys left behind by older versions); it
    never extends an existing window.
    """

    async def _run() -> tuple[int, int]:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, window_seconds, nx=True)
            pipe.ttl(key)
            count, _, ttl = await pipe.execute()
        return int(count), int(ttl)

    if timeout_seconds is not None and timeout_seconds > 0:
        return await asyncio.wait_for(_run(), timeout=timeout_seconds)
    return await _run()


async def check_rate_limit(
    redis: Redis,
    *,
    key: str,
    limit: int,
    window_seconds: int = 60,
    scope: str,
    failure_policy: FailurePolicy = "fail_closed",
    timeout_seconds: float | None = None,
) -> None:
    try:
        count, ttl = await _incr_with_ttl(
            redis,
            key=key,
            window_seconds=window_seconds,
            timeout_seconds=timeout_seconds,
        )
    except Exception:
        _warn_redis_failure(scope, failure_policy)
        if failure_policy == "fail_open":
            metrics.RATE_LIMIT_FAIL_OPEN.labels(scope=scope, op="check").inc()
            return
        raise ServiceUnavailable(
            "Rate limiter unavailable",
            code="rate_limit_unavailable",
            details={"retryable": True},
            headers={"Retry-After": "1"},
        ) from None

    if count > limit:
        metrics.RATE_LIMIT_REJECTED.labels(scope=scope).inc()
        retry_after = max(int(ttl) if ttl and ttl > 0 else 0, 1)
        raise RateLimited(
            "Too many requests",
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
