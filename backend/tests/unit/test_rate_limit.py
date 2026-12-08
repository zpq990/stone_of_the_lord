"""Unit tests for fixed-window rate limiting metrics."""

from __future__ import annotations

import fakeredis.aioredis
import pytest

from app.common import metrics
from app.common.errors import RateLimited
from app.common.rate_limit import check_rate_limit


def _rejected(scope: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("stone_rate_limit_rejected_total", {"scope": scope})
        or 0.0
    )


async def test_rejection_increments_scope_counter() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        await check_rate_limit(redis, key="rl:test", limit=1, scope="auth")
        before = _rejected("auth")
        login_before = _rejected("login")
        with pytest.raises(RateLimited):
            await check_rate_limit(redis, key="rl:test", limit=1, scope="auth")
        assert _rejected("auth") == before + 1
        # A different limiter must not inherit the rejection.
        assert _rejected("login") == login_before
    finally:
        await redis.aclose()


async def test_allowed_request_does_not_increment() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        before = _rejected("sales_action")
        await check_rate_limit(redis, key="rl:ok", limit=5, scope="sales_action")
        assert _rejected("sales_action") == before
    finally:
        await redis.aclose()
