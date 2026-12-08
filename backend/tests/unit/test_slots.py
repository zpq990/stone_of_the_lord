"""Unit tests for Redis concurrency-slot leases."""

from __future__ import annotations

import asyncio

import fakeredis.aioredis
import pytest
from pydantic import ValidationError

from app.agents.generation import (
    SlotLeaseHeartbeat,
    acquire_generation_slots,
    generation_slot_key,
    video_slot_key,
)
from app.common import metrics
from app.common.errors import RateLimited, ServiceUnavailable
from app.core.config import Settings


async def _redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def test_slot_keys_are_user_scoped() -> None:
    from uuid import uuid4

    user_id = uuid4()
    assert generation_slot_key(user_id) == f"gen:slots:v2:{user_id}"
    assert video_slot_key(user_id) == f"video:slots:v2:{user_id}"
    assert generation_slot_key(user_id) != video_slot_key(user_id)


def test_slot_heartbeat_must_be_shorter_than_ttl() -> None:
    with pytest.raises(ValidationError):
        Settings(slot_lease_ttl_seconds=10, slot_lease_heartbeat_seconds=10)


async def test_acquire_reserves_members_with_expiry() -> None:
    redis = await _redis()
    try:
        slots = await acquire_generation_slots(
            redis, key="gen:test", limit=2, count=2, ttl_seconds=30
        )
        assert len(slots) == 2
        assert len({slot.member for slot in slots}) == 2
        members = await redis.zrange("gen:test", 0, -1, withscores=True)
        assert len(members) == 2
        now = float((await redis.time())[0])
        assert {member for member, _ in members} == {slot.member for slot in slots}
        for _, score in members:
            assert float(score) >= now + 25
        assert await redis.pttl("gen:test") > 0
    finally:
        await redis.aclose()


async def test_capacity_is_all_or_nothing() -> None:
    redis = await _redis()
    try:
        with pytest.raises(RateLimited) as info:
            await acquire_generation_slots(redis, key="gen:test", limit=2, count=3)
        assert info.value.details == {"required": 3, "active": 0, "limit": 2}
        assert await redis.zcard("gen:test") == 0

        await acquire_generation_slots(redis, key="gen:test", limit=2, count=1)
        with pytest.raises(RateLimited) as info:
            await acquire_generation_slots(redis, key="gen:test", limit=2, count=2)
        assert info.value.details == {"required": 2, "active": 1, "limit": 2}
        assert await redis.zcard("gen:test") == 1
    finally:
        await redis.aclose()


async def test_release_removes_only_own_member_and_is_idempotent() -> None:
    redis = await _redis()
    try:
        slots = await acquire_generation_slots(redis, key="gen:test", limit=2, count=2)
        await slots[0].release()
        assert await redis.zcard("gen:test") == 1
        assert await redis.zscore("gen:test", slots[1].member) is not None

        await slots[0].release()
        assert await redis.zcard("gen:test") == 1

        await slots[1].release()
        assert await redis.zcard("gen:test") == 0
    finally:
        await redis.aclose()


async def test_expired_members_are_reclaimed_on_acquire() -> None:
    redis = await _redis()
    try:
        await redis.zadd("gen:test", {"stale": 1.0})
        slots = await acquire_generation_slots(redis, key="gen:test", limit=1, count=1)
        assert await redis.zscore("gen:test", "stale") is None
        assert await redis.zcard("gen:test") == 1
        assert await redis.zscore("gen:test", slots[0].member) is not None
    finally:
        await redis.aclose()


async def test_heartbeat_renews_member_and_ttl() -> None:
    redis = await _redis()
    try:
        heartbeat = SlotLeaseHeartbeat(redis, ttl_seconds=30, interval_seconds=5)
        slots = await acquire_generation_slots(
            redis,
            key="gen:test",
            limit=1,
            count=1,
            ttl_seconds=30,
            heartbeat=heartbeat,
        )
        before = float(await redis.zscore("gen:test", slots[0].member))
        beats = _sample("stone_slot_heartbeat_duration_seconds_count")
        last_success = _sample("stone_slot_heartbeat_last_success_timestamp_seconds")
        await asyncio.sleep(0.01)
        assert await heartbeat.beat() == 1
        assert _sample("stone_slot_heartbeat_duration_seconds_count") == beats + 1
        assert _sample("stone_slot_heartbeat_last_success_timestamp_seconds") > last_success
        after = float(await redis.zscore("gen:test", slots[0].member))
        assert after > before
        assert await redis.pttl("gen:test") > 0

        await slots[0].release()
        assert await redis.zcard("gen:test") == 0
    finally:
        await redis.aclose()


async def test_heartbeat_does_not_revive_removed_member() -> None:
    redis = await _redis()
    try:
        heartbeat = SlotLeaseHeartbeat(redis, ttl_seconds=30, interval_seconds=5)
        slots = await acquire_generation_slots(
            redis,
            key="gen:test",
            limit=1,
            count=1,
            ttl_seconds=30,
            heartbeat=heartbeat,
        )
        await redis.zrem("gen:test", slots[0].member)
        beats = _sample("stone_slot_heartbeat_duration_seconds_count")
        last_success = _sample("stone_slot_heartbeat_last_success_timestamp_seconds")
        await heartbeat.beat()
        assert await redis.zcard("gen:test") == 0
        assert _sample("stone_slot_heartbeat_duration_seconds_count") == beats + 1
        # The local slot set is non-empty, so the cycle still succeeds; only the
        # Redis ZADD is a no-op for the removed member.
        assert _sample("stone_slot_heartbeat_last_success_timestamp_seconds") > last_success
    finally:
        await redis.aclose()


def _sample(name: str, **labels: str) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


async def test_heartbeat_without_slots_records_duration_but_not_success() -> None:
    redis = await _redis()
    try:
        heartbeat = SlotLeaseHeartbeat(redis, ttl_seconds=30, interval_seconds=5)
        beats = _sample("stone_slot_heartbeat_duration_seconds_count")
        last_success = _sample("stone_slot_heartbeat_last_success_timestamp_seconds")
        assert await heartbeat.beat() == 0
        assert _sample("stone_slot_heartbeat_duration_seconds_count") == beats + 1
        assert _sample("stone_slot_heartbeat_last_success_timestamp_seconds") == last_success
    finally:
        await redis.aclose()


async def test_slot_metrics_track_acquire_limit_and_release() -> None:
    redis = await _redis()
    try:
        acquired = _sample("stone_slot_acquire_total", resource="generation", result="acquired")
        limited = _sample("stone_slot_acquire_total", resource="generation", result="limited")
        active = _sample("stone_slot_leases_active", resource="generation")

        slots = await acquire_generation_slots(
            redis, key="gen:metrics", limit=1, count=1, ttl_seconds=30
        )
        assert _sample("stone_slot_acquire_total", resource="generation", result="acquired") == (
            acquired + 1
        )
        assert _sample("stone_slot_leases_active", resource="generation") == active + 1

        with pytest.raises(RateLimited):
            await acquire_generation_slots(
                redis, key="gen:metrics", limit=1, count=1, ttl_seconds=30
            )
        assert _sample("stone_slot_acquire_total", resource="generation", result="limited") == (
            limited + 1
        )

        await slots[0].release()
        await slots[0].release()
        assert _sample("stone_slot_leases_active", resource="generation") == active
    finally:
        await redis.aclose()


async def test_video_slot_metrics_use_video_resource_label() -> None:
    redis = await _redis()
    try:
        before = _sample("stone_slot_leases_active", resource="video")
        slots = await acquire_generation_slots(
            redis,
            key="video:metrics",
            limit=1,
            count=1,
            ttl_seconds=30,
            resource="video",
        )
        assert _sample("stone_slot_leases_active", resource="video") == before + 1
        await slots[0].release()
        assert _sample("stone_slot_leases_active", resource="video") == before
    finally:
        await redis.aclose()


async def test_slot_acquire_counter_counts_requests_not_slots() -> None:
    redis = await _redis()
    try:
        acquired = _sample("stone_slot_acquire_total", resource="generation", result="acquired")
        active = _sample("stone_slot_leases_active", resource="generation")
        slots = await acquire_generation_slots(
            redis, key="gen:metrics-count", limit=5, count=2, ttl_seconds=30
        )
        assert _sample("stone_slot_acquire_total", resource="generation", result="acquired") == (
            acquired + 1
        )
        assert _sample("stone_slot_leases_active", resource="generation") == active + 2
        for slot in slots:
            await slot.release()
        assert _sample("stone_slot_leases_active", resource="generation") == active
    finally:
        await redis.aclose()


class _BrokenPipelineRedis:
    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")


async def test_acquire_maps_redis_error_to_503() -> None:
    before_slot = (
        metrics.REGISTRY.get_sample_value(
            "stone_slot_acquire_total", {"resource": "generation", "result": "unavailable"}
        )
        or 0.0
    )
    before_degraded = (
        metrics.REGISTRY.get_sample_value(
            "stone_redis_degraded_total", {"component": "slots", "op": "acquire"}
        )
        or 0.0
    )
    with pytest.raises(ServiceUnavailable) as info:
        await acquire_generation_slots(
            _BrokenPipelineRedis(),  # type: ignore[arg-type]
            key="gen:test",
            limit=2,
            count=1,
        )
    assert info.value.code == "slot_unavailable"
    assert info.value.details == {"retryable": True}
    assert info.value.headers["Retry-After"] == "1"
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_slot_acquire_total", {"resource": "generation", "result": "unavailable"}
        )
        or 0.0
    ) == before_slot + 1
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_redis_degraded_total", {"component": "slots", "op": "acquire"}
        )
        or 0.0
    ) == before_degraded + 1
