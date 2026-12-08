from __future__ import annotations

from uuid import uuid4

import fakeredis.aioredis

from app.common.aggregate_stream import AggregateStreamRegistry


def _registry(redis, *, ttl: int = 60) -> AggregateStreamRegistry:
    return AggregateStreamRegistry(redis, ttl_seconds=ttl)


async def test_register_and_authorize_round_trip() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    registry = _registry(redis)
    aggregate_id = uuid4()
    tenant_id = uuid4()
    user_id = uuid4()
    meta = {
        "mode": "aggregate",
        "aggregate_id": str(aggregate_id),
        "streams": [{"stream_id": "research", "status": "running"}],
    }

    await registry.register(
        aggregate_id,
        tenant_id=tenant_id,
        user_id=user_id,
        intents=["research", "copywriting"],
        meta=meta,
    )

    assert await registry.authorize(aggregate_id, tenant_id=tenant_id, user_id=user_id) == meta
    assert await redis.ttl(AggregateStreamRegistry.key(aggregate_id)) > 0


async def test_authorize_rejects_other_user_and_missing_key() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    registry = _registry(redis)
    aggregate_id = uuid4()
    tenant_id = uuid4()
    user_id = uuid4()
    await registry.register(
        aggregate_id,
        tenant_id=tenant_id,
        user_id=user_id,
        intents=["research", "copywriting"],
        meta={"mode": "aggregate"},
    )

    assert await registry.authorize(aggregate_id, tenant_id=tenant_id, user_id=uuid4()) is None
    assert await registry.authorize(aggregate_id, tenant_id=uuid4(), user_id=user_id) is None
    assert await registry.authorize(uuid4(), tenant_id=tenant_id, user_id=user_id) is None


async def test_touch_refreshes_ttl() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    registry = _registry(redis, ttl=120)
    aggregate_id = uuid4()
    await registry.register(
        aggregate_id,
        tenant_id=uuid4(),
        user_id=uuid4(),
        intents=["research", "copywriting"],
        meta={},
    )
    await redis.expire(AggregateStreamRegistry.key(aggregate_id), 1)

    await registry.touch(aggregate_id)

    assert await redis.ttl(AggregateStreamRegistry.key(aggregate_id)) > 1


async def test_mark_terminal_done_and_error() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    registry = _registry(redis)
    aggregate_id = uuid4()
    await registry.register(
        aggregate_id,
        tenant_id=uuid4(),
        user_id=uuid4(),
        intents=["research", "copywriting"],
        meta={},
    )

    assert await registry.terminal(aggregate_id) is None

    done = {"mode": "aggregate", "status": "partial", "streams": []}
    await registry.mark_terminal(aggregate_id, "done", done)
    assert await registry.terminal(aggregate_id) == ("done", done)

    await registry.mark_terminal(aggregate_id, "error", {"code": "boom"})
    assert await registry.terminal(aggregate_id) == ("error", {"code": "boom"})


async def test_bytes_redis_values_are_supported() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    registry = _registry(redis)
    aggregate_id = uuid4()
    tenant_id = uuid4()
    user_id = uuid4()
    meta = {"mode": "aggregate", "aggregate_id": str(aggregate_id)}
    await registry.register(
        aggregate_id,
        tenant_id=tenant_id,
        user_id=user_id,
        intents=["research", "copywriting"],
        meta=meta,
    )

    assert await registry.authorize(aggregate_id, tenant_id=tenant_id, user_id=user_id) == meta
    await registry.mark_terminal(aggregate_id, "done", {"status": "completed"})
    assert await registry.terminal(aggregate_id) == ("done", {"status": "completed"})


class _RecordingRedis:
    def __init__(self, inner: object) -> None:
        self.inner = inner
        self.transactions: list[bool] = []

    def pipeline(self, transaction: bool = True) -> object:
        self.transactions.append(transaction)
        return self.inner.pipeline(transaction=transaction)  # type: ignore[attr-defined]

    def __getattr__(self, name: str) -> object:
        return getattr(self.inner, name)


async def test_registry_writes_use_transactions() -> None:
    redis = _RecordingRedis(fakeredis.aioredis.FakeRedis(decode_responses=True))
    registry = _registry(redis)
    aggregate_id = uuid4()

    await registry.register(
        aggregate_id,
        tenant_id=uuid4(),
        user_id=uuid4(),
        intents=["research"],
        meta={"aggregate_id": str(aggregate_id)},
    )
    await registry.mark_terminal(aggregate_id, "done", {"status": "completed"})

    assert redis.transactions == [True, True]
