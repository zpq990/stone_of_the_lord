"""Unit tests for the instance identity guard."""

from __future__ import annotations

import asyncio
import logging

import fakeredis.aioredis
import pytest

from app.common import metrics
from app.common.instance_guard import InstancePresence


async def _redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def _sample(name: str) -> float:
    return metrics.REGISTRY.get_sample_value(name) or 0.0


def _guard(
    redis: object,
    *,
    instance_id: str = "inst",
    boot_id: str = "boot-1",
    interval_seconds: int = 5,
) -> InstancePresence:
    return InstancePresence(
        redis,  # type: ignore[arg-type]
        instance_id=instance_id,
        ttl_seconds=30,
        interval_seconds=interval_seconds,
        boot_id=boot_id,
    )


async def test_first_touch_registers_this_boot() -> None:
    redis = await _redis()
    try:
        guard = _guard(redis)
        assert await guard.touch() == 1
        assert await redis.zcard("instance:live:v1:inst") == 1
        assert await redis.pttl("instance:live:v1:inst") > 0
        assert _sample("stone_instance_same_id_count") == 1
    finally:
        await redis.aclose()


async def test_live_member_with_the_same_id_is_reported_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    redis = await _redis()
    try:
        first = _guard(redis, boot_id="boot-1")
        second = _guard(redis, boot_id="boot-2")
        assert await first.touch() == 1
        duplicates = _sample("stone_instance_duplicate_id_total")
        with caplog.at_level(logging.WARNING):
            assert await second.touch() == 2
            assert await second.touch() == 2
        assert _sample("stone_instance_duplicate_id_total") == duplicates + 2
        assert _sample("stone_instance_same_id_count") == 2
        # Warn once per transition, not once per cycle.
        assert caplog.text.count("is shared by") == 1
    finally:
        await redis.aclose()


async def test_distinct_ids_do_not_interfere() -> None:
    redis = await _redis()
    try:
        first = _guard(redis, instance_id="a", boot_id="boot-a")
        second = _guard(redis, instance_id="b", boot_id="boot-b")
        assert await first.touch() == 1
        assert await second.touch() == 1
        assert await redis.zcard("instance:live:v1:a") == 1
        assert await redis.zcard("instance:live:v1:b") == 1
    finally:
        await redis.aclose()


async def test_expired_members_are_swept_before_counting() -> None:
    redis = await _redis()
    try:
        await redis.zadd("instance:live:v1:inst", {"crashed": 1.0})
        guard = _guard(redis)
        assert await guard.touch() == 1
        assert await redis.zscore("instance:live:v1:inst", "crashed") is None
    finally:
        await redis.aclose()


async def test_close_removes_only_this_boot() -> None:
    redis = await _redis()
    try:
        first = _guard(redis, boot_id="boot-1")
        second = _guard(redis, boot_id="boot-2")
        await first.touch()
        await second.touch()
        await second.close()
        assert await redis.zcard("instance:live:v1:inst") == 1
        assert await redis.zscore("instance:live:v1:inst", "boot-1") is not None
        assert _sample("stone_instance_same_id_count") == 0
    finally:
        await redis.aclose()


class _BrokenRedis:
    async def time(self) -> tuple[int, int]:
        raise ConnectionError("redis down")

    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis down")


async def test_loop_counts_redis_failures_instead_of_crashing() -> None:
    failures = _sample("stone_instance_guard_failures_total")
    guard = _guard(_BrokenRedis(), interval_seconds=3600)
    await guard.start()
    try:
        for _ in range(5):
            await asyncio.sleep(0)
    finally:
        await guard.close()
    assert _sample("stone_instance_guard_failures_total") == failures + 1
