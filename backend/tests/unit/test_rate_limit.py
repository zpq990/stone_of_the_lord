"""Unit tests for fixed-window rate limiting."""

from __future__ import annotations

import asyncio
from typing import Any

import fakeredis.aioredis
import pytest

from app.common import metrics
from app.common.errors import RateLimited, ServiceUnavailable
from app.common.rate_limit import check_rate_limit


def _rejected(scope: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("stone_rate_limit_rejected_total", {"scope": scope})
        or 0.0
    )


def _fail_open(scope: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_rate_limit_fail_open_total", {"scope": scope, "op": "check"}
        )
        or 0.0
    )


class _BrokenRedis:
    def pipeline(self, transaction: bool = True) -> Any:
        raise ConnectionError("redis unavailable")


class _SlowPipeline:
    async def __aenter__(self) -> _SlowPipeline:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def incr(self, key: str) -> None:
        return None

    def expire(self, key: str, seconds: int, *, nx: bool = False) -> None:
        return None

    def ttl(self, key: str) -> None:
        return None

    async def execute(self) -> list[Any]:
        await asyncio.sleep(1)
        return [1, True, 60]


class _SlowRedis:
    def pipeline(self, transaction: bool = True) -> _SlowPipeline:
        return _SlowPipeline()


class _CancelledRedis:
    def pipeline(self, transaction: bool = True) -> Any:
        raise asyncio.CancelledError


class _RecordingPipeline:
    def __init__(self, calls: list[tuple[str, Any]], transaction: bool) -> None:
        self.calls = calls
        self.transaction = transaction

    async def __aenter__(self) -> _RecordingPipeline:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def incr(self, key: str) -> None:
        self.calls.append(("incr", key))

    def expire(self, key: str, seconds: int, *, nx: bool = False) -> None:
        self.calls.append(("expire", (key, seconds, nx)))

    def ttl(self, key: str) -> None:
        self.calls.append(("ttl", key))

    async def execute(self) -> list[Any]:
        self.calls.append(("execute", None))
        return [1, True, 60]


class _RecordingRedis:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.transaction: bool | None = None

    def pipeline(self, transaction: bool = True) -> _RecordingPipeline:
        self.transaction = transaction
        return _RecordingPipeline(self.calls, transaction)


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


async def test_allowed_request_does_not_increment_rejected() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        before = _rejected("sales_action")
        await check_rate_limit(redis, key="rl:ok", limit=5, scope="sales_action")
        assert _rejected("sales_action") == before
    finally:
        await redis.aclose()


async def test_legacy_key_without_ttl_is_repaired_on_allowed_request() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        await redis.set("rl:legacy", "1")
        await check_rate_limit(redis, key="rl:legacy", limit=10, scope="auth")
        assert 0 < await redis.ttl("rl:legacy") <= 60
    finally:
        await redis.aclose()


async def test_legacy_key_without_ttl_is_repaired_on_rejection() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        await redis.set("rl:legacy", "601")
        with pytest.raises(RateLimited) as exc:
            await check_rate_limit(redis, key="rl:legacy", limit=60, scope="auth")
        assert int(exc.value.headers["Retry-After"]) >= 1
        assert exc.value.headers["X-RateLimit-Limit"] == "60"
        assert exc.value.headers["X-RateLimit-Remaining"] == "0"
        assert await redis.ttl("rl:legacy") > 0
    finally:
        await redis.aclose()


async def test_limiter_uses_one_transactional_pipeline() -> None:
    redis = _RecordingRedis()
    await check_rate_limit(
        redis,  # type: ignore[arg-type]
        key="rl:record",
        limit=10,
        window_seconds=30,
        scope="auth",
    )
    assert redis.transaction is True
    assert redis.calls == [
        ("incr", "rl:record"),
        ("expire", ("rl:record", 30, True)),
        ("ttl", "rl:record"),
        ("execute", None),
    ]


async def test_redis_error_fails_open_with_metric() -> None:
    before = _fail_open("auth")
    rejected_before = _rejected("auth")
    await check_rate_limit(
        _BrokenRedis(),  # type: ignore[arg-type]
        key="rl:broken",
        limit=1,
        scope="auth",
        failure_policy="fail_open",
    )
    assert _fail_open("auth") == before + 1
    assert _rejected("auth") == rejected_before


async def test_redis_error_fails_closed_with_503() -> None:
    before = _fail_open("login")
    rejected_before = _rejected("login")
    with pytest.raises(ServiceUnavailable) as exc:
        await check_rate_limit(
            _BrokenRedis(),  # type: ignore[arg-type]
            key="rl:broken",
            limit=1,
            scope="login",
        )
    assert exc.value.status_code == 503
    assert exc.value.code == "rate_limit_unavailable"
    assert exc.value.details == {"retryable": True}
    assert exc.value.headers["Retry-After"] == "1"
    assert _fail_open("login") == before
    assert _rejected("login") == rejected_before


async def test_redis_timeout_fails_open() -> None:
    before = _fail_open("auth")
    await check_rate_limit(
        _SlowRedis(),  # type: ignore[arg-type]
        key="rl:slow",
        limit=1,
        scope="auth",
        failure_policy="fail_open",
        timeout_seconds=0.01,
    )
    assert _fail_open("auth") == before + 1


async def test_cancellation_is_not_swallowed() -> None:
    with pytest.raises(asyncio.CancelledError):
        await check_rate_limit(
            _CancelledRedis(),  # type: ignore[arg-type]
            key="rl:cancel",
            limit=1,
            scope="auth",
            failure_policy="fail_open",
        )
