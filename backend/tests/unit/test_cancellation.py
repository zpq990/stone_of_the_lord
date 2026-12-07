from __future__ import annotations

from uuid import uuid4

import fakeredis.aioredis

from app.common.cancellation import CancellationStore


async def test_request_clear_and_ttl() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = CancellationStore(redis, ttl_seconds=60)
    task_id = uuid4()

    assert await store.requested(task_id) is False
    await store.request(task_id)
    assert await store.requested(task_id) is True
    assert await redis.ttl(CancellationStore.key(task_id)) > 0

    await store.clear(task_id)
    assert await store.requested(task_id) is False


async def test_bytes_redis_is_supported() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    store = CancellationStore(redis, ttl_seconds=60)
    task_id = uuid4()

    await store.request(task_id)
    assert await store.requested(task_id) is True
    await store.clear(task_id)
    assert await store.requested(task_id) is False
