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
from app.common.errors import RateLimited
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
        await asyncio.sleep(0.01)
        assert await heartbeat.beat() == 1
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
        await heartbeat.beat()
        assert await redis.zcard("gen:test") == 0
    finally:
        await redis.aclose()
