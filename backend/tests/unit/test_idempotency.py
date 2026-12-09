"""Unit tests for the idempotency guard's Redis degradation semantics."""

from __future__ import annotations

import asyncio
import json
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest

from app.common import metrics
from app.common.errors import IdempotencyInProgress, ServiceUnavailable
from app.common.idempotency import CachedReplay, IdempotencyGuard


class _BrokenRedis:
    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def get(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")


class _SlowRedis:
    async def set(self, *args: object, **kwargs: object) -> None:
        await asyncio.sleep(1)

    async def get(self, *args: object, **kwargs: object) -> None:
        await asyncio.sleep(1)


class _ExplodingRedis:
    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"unexpected Redis access: {name}")


class _PipelineBrokenRedis:
    def __init__(self, inner: object) -> None:
        self.inner = inner

    async def set(self, *args: object, **kwargs: object) -> object:
        return await self.inner.set(*args, **kwargs)  # type: ignore[attr-defined]

    async def get(self, *args: object, **kwargs: object) -> object:
        return await self.inner.get(*args, **kwargs)  # type: ignore[attr-defined]

    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")


def _key(user_id: UUID, key: str = "k") -> str:
    return f"idem:{user_id}:{key}"


def _degraded(op: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_redis_degraded_total", {"component": "idempotency", "op": op}
        )
        or 0.0
    )


async def test_no_header_never_touches_redis() -> None:
    guard = IdempotencyGuard(_ExplodingRedis(), uuid4(), None)  # type: ignore[arg-type]
    await guard.acquire()
    assert await guard.complete(201, {"ok": True}) == {"ok": True}
    await guard.abort()


async def test_completed_key_replays_original_response() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    user_id = uuid4()
    first = IdempotencyGuard(redis, user_id, "k")
    await first.acquire()
    await first.complete(201, {"id": "1"})

    second = IdempotencyGuard(redis, user_id, "k")
    with pytest.raises(CachedReplay) as info:
        await second.acquire()
    assert info.value.status_code == 201
    assert info.value.body == {"id": "1"}


async def test_running_key_returns_409_with_retry_after() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    user_id = uuid4()
    first = IdempotencyGuard(redis, user_id, "k")
    await first.acquire()

    second = IdempotencyGuard(redis, user_id, "k")
    with pytest.raises(IdempotencyInProgress) as info:
        await second.acquire()
    assert info.value.headers["Retry-After"] == "1"


async def test_corrupt_state_returns_409_not_500() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    user_id = uuid4()
    for raw in ("[]", '{"s":"done"}'):
        await redis.set(_key(user_id), raw)
        guard = IdempotencyGuard(redis, user_id, "k")
        with pytest.raises(IdempotencyInProgress) as info:
            await guard.acquire()
        assert info.value.details == {"reason": "corrupt_state"}
        assert info.value.headers["Retry-After"] == "1"


async def test_acquire_maps_redis_io_error_to_503() -> None:
    before = _degraded("acquire")
    guard = IdempotencyGuard(_BrokenRedis(), uuid4(), "k")  # type: ignore[arg-type]
    with pytest.raises(ServiceUnavailable) as info:
        await guard.acquire()
    assert info.value.code == "idempotency_unavailable"
    assert info.value.details == {"retryable": True}
    assert info.value.headers["Retry-After"] == "1"
    assert _degraded("acquire") == before + 1


async def test_acquire_timeout_maps_to_503() -> None:
    guard = IdempotencyGuard(
        _SlowRedis(),  # type: ignore[arg-type]
        uuid4(),
        "k",
        timeout_seconds=0.01,
    )
    with pytest.raises(ServiceUnavailable) as info:
        await guard.acquire()
    assert info.value.code == "idempotency_unavailable"


async def test_complete_failure_is_best_effort() -> None:
    inner = fakeredis.aioredis.FakeRedis(decode_responses=True)
    redis = _PipelineBrokenRedis(inner)
    before = _degraded("complete")
    guard = IdempotencyGuard(redis, uuid4(), "k")  # type: ignore[arg-type]
    await guard.acquire()
    assert await guard.complete(201, {"id": "1"}) == {"id": "1"}
    assert _degraded("complete") == before + 1


async def test_abort_failure_is_best_effort() -> None:
    inner = fakeredis.aioredis.FakeRedis(decode_responses=True)
    redis = _PipelineBrokenRedis(inner)
    before = _degraded("abort")
    guard = IdempotencyGuard(redis, uuid4(), "k")  # type: ignore[arg-type]
    await guard.acquire()
    await guard.abort()
    assert _degraded("abort") == before + 1


async def test_abort_after_complete_keeps_completed_record() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    user_id = uuid4()
    guard = IdempotencyGuard(redis, user_id, "k")
    await guard.acquire()
    await guard.complete(201, {"id": "1"})
    await guard.abort()

    raw = await redis.get(_key(user_id))
    assert raw is not None
    assert json.loads(raw)["s"] == "done"


async def test_owner_mismatch_does_not_overwrite_or_delete() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    user_id = uuid4()
    guard = IdempotencyGuard(redis, user_id, "k")
    await guard.acquire()
    await redis.set(_key(user_id), json.dumps({"s": "running", "owner": "other"}))

    await guard.complete(201, {"id": "1"})
    assert json.loads(await redis.get(_key(user_id)))["s"] == "running"

    await guard.abort()
    assert await redis.exists(_key(user_id)) == 1


def test_storage_key_is_scoped_and_hashed() -> None:
    user = uuid4()
    redis = _ExplodingRedis()
    first = IdempotencyGuard(redis, user, "k", scope="/api/v1/a")  # type: ignore[arg-type]
    same = IdempotencyGuard(redis, user, "k", scope="/api/v1/a")  # type: ignore[arg-type]
    other_route = IdempotencyGuard(redis, user, "k", scope="/api/v1/b")  # type: ignore[arg-type]
    other_user = IdempotencyGuard(redis, uuid4(), "k", scope="/api/v1/a")  # type: ignore[arg-type]
    disabled = IdempotencyGuard(redis, user, None, scope="/api/v1/a")  # type: ignore[arg-type]

    assert first.storage_key == same.storage_key
    assert first.storage_key != other_route.storage_key
    assert first.storage_key != other_user.storage_key
    assert first.storage_key is not None
    assert len(first.storage_key) == 64
    assert disabled.storage_key is None
