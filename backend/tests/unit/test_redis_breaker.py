from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import fakeredis.aioredis
import pytest

from app.common import metrics
from app.core.config import Settings
from app.orchestration.breaker import (
    CircuitBreaker,
    RedisCircuitBreaker,
    build_breaker,
)


class FakeClock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def redis() -> AsyncIterator[fakeredis.aioredis.FakeRedis]:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()


def _breaker(
    redis: Any,
    clock: FakeClock,
    *,
    intent: str = "research",
    failure_threshold: int = 2,
    cooldown_seconds: float = 10.0,
    half_open_probes: int = 1,
    probe_lease_seconds: float = 60.0,
) -> RedisCircuitBreaker:
    return RedisCircuitBreaker(
        redis=redis,
        intent=intent,
        failure_threshold=failure_threshold,
        cooldown_seconds=cooldown_seconds,
        half_open_probes=half_open_probes,
        probe_lease_seconds=probe_lease_seconds,
        clock=clock,
    )


async def test_two_instances_share_state(redis: Any) -> None:
    clock = FakeClock()
    first = _breaker(redis, clock)
    second = _breaker(redis, clock)

    for _ in range(2):
        await first.record_failure()

    allowed, retry_after = await second.allow()
    assert allowed is False
    assert retry_after == pytest.approx(10.0)

    raw = await redis.hgetall("gateway:breaker:v1:research")
    assert raw["state"] == "open"


async def test_half_open_allows_single_probe_across_instances(redis: Any) -> None:
    clock = FakeClock()
    first = _breaker(redis, clock, failure_threshold=1)
    second = _breaker(redis, clock, failure_threshold=1)
    await first.record_failure()

    clock.now += 10.0
    results = await asyncio.gather(first.allow(), second.allow())
    assert sum(1 for allowed, _ in results if allowed) == 1

    raw = await redis.hgetall("gateway:breaker:v1:research")
    assert raw["state"] == "half_open"
    assert raw["probes_remaining"] == "0"


async def test_probe_failure_reopens(redis: Any) -> None:
    clock = FakeClock()
    first = _breaker(redis, clock, failure_threshold=1)
    second = _breaker(redis, clock, failure_threshold=1)
    await first.record_failure()

    clock.now += 10.0
    assert (await first.allow())[0] is True
    await first.record_failure()

    allowed, retry_after = await second.allow()
    assert allowed is False
    assert retry_after == pytest.approx(10.0)
    assert (await redis.hgetall("gateway:breaker:v1:research"))["state"] == "open"


async def test_probe_lease_expiry_reopens(redis: Any) -> None:
    clock = FakeClock()
    first = _breaker(redis, clock, failure_threshold=1, probe_lease_seconds=5.0)
    second = _breaker(redis, clock, failure_threshold=1, probe_lease_seconds=5.0)
    await first.record_failure()

    clock.now += 10.0
    assert (await first.allow())[0] is True

    clock.now += 5.0
    allowed, retry_after = await second.allow()
    assert allowed is False
    assert retry_after == pytest.approx(10.0)
    assert (await redis.hgetall("gateway:breaker:v1:research"))["state"] == "open"

    clock.now += 10.0
    assert (await second.allow())[0] is True


async def test_probe_success_closes(redis: Any) -> None:
    clock = FakeClock()
    breaker = _breaker(redis, clock, failure_threshold=1)
    await breaker.record_failure()

    clock.now += 10.0
    assert (await breaker.allow())[0] is True
    await breaker.record_success()

    assert await redis.exists("gateway:breaker:v1:research") == 0
    assert await breaker.allow() == (True, 0.0)


async def test_success_in_open_is_ignored(redis: Any) -> None:
    clock = FakeClock()
    breaker = _breaker(redis, clock, failure_threshold=1)
    await breaker.record_failure()

    await breaker.record_success()

    allowed, _ = await breaker.allow()
    assert allowed is False
    assert (await redis.hgetall("gateway:breaker:v1:research"))["state"] == "open"


async def test_failure_in_open_does_not_extend_cooldown(redis: Any) -> None:
    clock = FakeClock()
    breaker = _breaker(redis, clock, failure_threshold=1)
    await breaker.record_failure()

    clock.now += 5.0
    await breaker.record_failure()

    clock.now += 5.0
    assert (await breaker.allow())[0] is True


async def test_success_in_closed_does_not_create_key(redis: Any) -> None:
    clock = FakeClock()
    breaker = _breaker(redis, clock)

    assert await breaker.allow() == (True, 0.0)
    await breaker.record_success()
    assert await redis.exists("gateway:breaker:v1:research") == 0


async def test_state_key_has_ttl(redis: Any) -> None:
    clock = FakeClock()
    breaker = _breaker(redis, clock, failure_threshold=5)
    await breaker.record_failure()

    ttl = await redis.ttl("gateway:breaker:v1:research")
    assert ttl > 0


async def test_disabled_breaker_does_not_touch_redis(redis: Any) -> None:
    breaker = RedisCircuitBreaker(
        redis=redis,
        intent="research",
        enabled=False,
        failure_threshold=1,
        clock=FakeClock(),
    )

    await breaker.record_failure()
    assert await redis.exists("gateway:breaker:v1:research") == 0
    assert await breaker.allow() == (True, 0.0)


async def test_redis_error_fails_open() -> None:
    class BrokenRedis:
        async def hgetall(self, key: str) -> dict[str, Any]:
            raise RuntimeError("redis down")

        async def time(self) -> list[int]:
            raise RuntimeError("redis down")

    breaker = RedisCircuitBreaker(redis=BrokenRedis(), intent="fail-open-error")  # type: ignore[arg-type]

    def failed(op: str) -> float:
        return (
            metrics.REGISTRY.get_sample_value(
                "stone_gateway_breaker_fail_open_total",
                {"intent": "fail-open-error", "op": op},
            )
            or 0.0
        )

    assert await breaker.allow() == (True, 0.0)
    await breaker.record_failure()
    await breaker.record_success()
    assert failed("allow") == 1.0
    assert failed("record_failure") == 1.0
    assert failed("record_success") == 1.0


async def test_redis_timeout_fails_open() -> None:
    class SlowRedis:
        async def hgetall(self, key: str) -> dict[str, Any]:
            await asyncio.sleep(0.2)
            return {}

    breaker = RedisCircuitBreaker(
        redis=SlowRedis(),  # type: ignore[arg-type]
        intent="research",
        redis_timeout_seconds=0.01,
    )

    assert await breaker.allow() == (True, 0.0)


async def test_bytes_and_malformed_hash(redis: Any) -> None:
    bytes_redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    try:
        clock = FakeClock()
        breaker = RedisCircuitBreaker(
            redis=bytes_redis,
            intent="copywriting",
            failure_threshold=1,
            cooldown_seconds=10.0,
            clock=clock,
        )
        await breaker.record_failure()
        assert (await breaker.allow())[0] is False

        await bytes_redis.hset(
            "gateway:breaker:v1:copywriting",
            mapping={"state": "bogus", "failures": "abc"},
        )
        assert await breaker.allow() == (True, 0.0)
        await breaker.record_failure()
        raw = await bytes_redis.hgetall("gateway:breaker:v1:copywriting")
        assert raw[b"failures"] == b"1"
    finally:
        await bytes_redis.aclose()


async def test_build_breaker_selects_backend(redis: Any) -> None:
    base = Settings()
    redis_settings = base.model_copy(update={"gateway_breaker_backend": "redis"})
    memory_settings = base.model_copy(update={"gateway_breaker_backend": "memory"})
    disabled_settings = base.model_copy(update={"gateway_breaker_enabled": False})

    assert isinstance(
        build_breaker(settings=redis_settings, intent="research", redis=redis),
        RedisCircuitBreaker,
    )
    assert isinstance(
        build_breaker(settings=redis_settings, intent="research", redis=None),
        CircuitBreaker,
    )
    assert isinstance(
        build_breaker(settings=memory_settings, intent="research", redis=redis),
        CircuitBreaker,
    )
    disabled = build_breaker(settings=disabled_settings, intent="research", redis=redis)
    assert isinstance(disabled, CircuitBreaker)
    assert disabled.enabled is False
