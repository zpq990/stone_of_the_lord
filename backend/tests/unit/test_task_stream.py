from __future__ import annotations

import asyncio
import time
from uuid import uuid4

import fakeredis.aioredis
import pytest

from app.common.task_stream import TaskStreamStore


def _store(redis, *, ttl: int = 60, max_events: int = 100) -> TaskStreamStore:
    return TaskStreamStore(redis, ttl_seconds=ttl, max_events=max_events)


async def test_append_and_read_round_trip() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis)
    task_id = uuid4()

    meta_id = await store.append(
        task_id,
        "meta",
        {"task_id": str(task_id), "delta": "你"},
        refresh_ttl=True,
    )
    token_id = await store.append(task_id, "token", {"delta": "好"})
    done_id = await store.append(task_id, "done", {"result_id": "r1"}, refresh_ttl=True)

    assert meta_id < token_id < done_id
    events = await store.read(task_id, block_ms=None)
    assert [event.event for event in events] == ["meta", "token", "done"]
    assert events[0].data["delta"] == "你"
    assert events[2].event_id == done_id
    assert await store.has_events(task_id) is True
    assert await redis.ttl(TaskStreamStore.key(task_id)) > 0


async def test_read_is_strictly_after_cursor() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis)
    task_id = uuid4()

    first = await store.append(task_id, "meta", {"n": 1})
    second = await store.append(task_id, "token", {"n": 2})
    await store.append(task_id, "done", {"n": 3})

    after_first = await store.read(task_id, after=first, block_ms=None)
    assert [event.event for event in after_first] == ["token", "done"]
    after_second = await store.read(task_id, after=second, block_ms=None)
    assert [event.event for event in after_second] == ["done"]


async def test_missing_stream_and_non_blocking_read() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis)
    task_id = uuid4()

    assert await store.read(task_id, block_ms=None) == []
    assert await store.read(task_id, block_ms=0) == []
    assert await store.has_events(task_id) is False


async def test_read_blocks_until_event_arrives() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis)
    task_id = uuid4()

    async def writer() -> None:
        await asyncio.sleep(0.02)
        await store.append(task_id, "token", {"delta": "x"})

    writer_task = asyncio.create_task(writer())
    started = time.monotonic()
    events = await store.read(task_id, block_ms=200)
    elapsed = time.monotonic() - started
    await writer_task

    assert [event.event for event in events] == ["token"]
    assert elapsed >= 0.01


async def test_refresh_ttl_only_on_request() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis, ttl=120)
    task_id = uuid4()

    await store.append(task_id, "meta", {}, refresh_ttl=True)
    ttl_after_meta = await redis.ttl(TaskStreamStore.key(task_id))
    await store.append(task_id, "token", {})
    ttl_after_token = await redis.ttl(TaskStreamStore.key(task_id))

    assert ttl_after_meta > 0
    assert ttl_after_token > 0
    assert ttl_after_token <= ttl_after_meta


async def test_malformed_event_is_skipped() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis)
    task_id = uuid4()

    valid = await store.append(task_id, "token", {"delta": "ok"})
    await redis.xadd(TaskStreamStore.key(task_id), {"event": "token", "data": "not-json"})
    await store.append(task_id, "done", {"result_id": "r"})

    events = await store.read(task_id, block_ms=None)
    assert [event.event for event in events] == ["token", "done"]
    assert events[0].event_id == valid


async def test_bytes_responses_are_supported() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    store = _store(redis)
    task_id = uuid4()

    event_id = await store.append(task_id, "meta", {"task_id": str(task_id)})
    events = await store.read(task_id, block_ms=None)

    assert isinstance(event_id, str)
    assert events[0].event == "meta"
    assert events[0].data["task_id"] == str(task_id)


@pytest.mark.parametrize("block_ms", [None, 0, -1])
async def test_non_positive_block_is_non_blocking(block_ms: int | None) -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis)
    started = time.monotonic()
    assert await store.read(uuid4(), block_ms=block_ms) == []
    assert time.monotonic() - started < 0.5


class _RecordingRedis:
    def __init__(self, inner: object) -> None:
        self.inner = inner
        self.transactions: list[bool] = []

    def pipeline(self, transaction: bool = True) -> object:
        self.transactions.append(transaction)
        return self.inner.pipeline(transaction=transaction)  # type: ignore[attr-defined]


async def test_append_always_sets_ttl_even_without_refresh() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store = _store(redis, ttl=60)
    task_id = uuid4()

    await store.append(task_id, "meta", {"task_id": str(task_id)}, refresh_ttl=False)

    assert await redis.ttl(TaskStreamStore.key(task_id)) > 0


async def test_append_uses_a_transaction() -> None:
    inner = fakeredis.aioredis.FakeRedis(decode_responses=True)
    redis = _RecordingRedis(inner)
    store = _store(redis, ttl=60)  # type: ignore[arg-type]

    await store.append(uuid4(), "meta", {}, refresh_ttl=True)

    assert redis.transactions == [True]
