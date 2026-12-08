from __future__ import annotations

from uuid import uuid4

import fakeredis.aioredis
import pytest

from app.common.cancellation import CancellationStore
from app.common.errors import ServiceUnavailable


class _BrokenRedis:
    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def exists(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def delete(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")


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


async def test_request_maps_redis_error_to_503() -> None:
    store = CancellationStore(_BrokenRedis(), ttl_seconds=60)  # type: ignore[arg-type]
    with pytest.raises(ServiceUnavailable) as info:
        await store.request(uuid4())
    assert info.value.code == "cancellation_unavailable"
    assert info.value.details == {"retryable": True}
    assert info.value.headers["Retry-After"] == "1"


async def test_requested_keeps_raising_for_watcher() -> None:
    store = CancellationStore(_BrokenRedis(), ttl_seconds=60)  # type: ignore[arg-type]
    with pytest.raises(ConnectionError):
        await store.requested(uuid4())
