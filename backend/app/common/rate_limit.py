"""Redis fixed-window rate limiting."""

from __future__ import annotations

from redis.asyncio import Redis

from app.common import metrics
from app.common.errors import RateLimited


async def check_rate_limit(
    redis: Redis,
    *,
    key: str,
    limit: int,
    window_seconds: int = 60,
    scope: str,
) -> None:
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, window_seconds)
    if count > limit:
        metrics.RATE_LIMIT_REJECTED.labels(scope=scope).inc()
        ttl = await redis.ttl(key)
        retry_after = max(int(ttl) if ttl and ttl > 0 else 0, 1)
        raise RateLimited(
            "Too many requests",
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
