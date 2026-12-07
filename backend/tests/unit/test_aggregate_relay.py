from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import fakeredis.aioredis

from app.common.aggregate_stream import AggregateStreamRegistry
from app.common.sse import encode_sse, parse_sse_frame
from app.common.task_stream import TaskStreamStore
from app.orchestration.aggregate import AggregateStreamRelay


def _deps(redis):
    store = TaskStreamStore(redis, ttl_seconds=60, max_events=100)
    registry = AggregateStreamRegistry(redis, ttl_seconds=60)
    return store, registry


async def test_relay_persists_frames_and_survives_consumer_disconnect() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store, registry = _deps(redis)
    aggregate_id = str(uuid4())
    await registry.register(
        aggregate_id,
        tenant_id=uuid4(),
        user_id=uuid4(),
        intents=["research", "copywriting"],
        meta={"mode": "aggregate", "aggregate_id": aggregate_id},
    )
    release = asyncio.Event()

    async def source() -> AsyncIterator[str]:
        yield encode_sse("meta", {"mode": "aggregate", "aggregate_id": aggregate_id})
        yield encode_sse("ping", {})
        yield encode_sse("token", {"stream_id": "research", "delta": "A"})
        await release.wait()
        yield encode_sse(
            "done",
            {"mode": "aggregate", "status": "completed", "streams": []},
        )

    tasks: set[asyncio.Task[None]] = set()
    relay = AggregateStreamRelay(
        source=source(),
        aggregate_id=aggregate_id,
        store=store,
        registry=registry,
        tasks=tasks,
        ping_seconds=1.0,
    )
    events = relay.events()

    meta = parse_sse_frame(await anext(events))
    ping = parse_sse_frame(await anext(events))
    token = parse_sse_frame(await anext(events))
    assert meta is not None and meta[0] == "meta"
    assert ping == ("ping", {})
    assert token is not None and token[0] == "token"

    # Closing the HTTP consumer must not cancel the detached producer.
    await events.aclose()
    release.set()
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=2.0)

    stored = await store.read(aggregate_id, block_ms=None)
    assert [event.event for event in stored] == ["meta", "token", "done"]
    assert all(event.event_id for event in stored)
    assert stored[0].data["aggregate_id"] == aggregate_id
    assert await registry.terminal(aggregate_id) == (
        "done",
        {"mode": "aggregate", "status": "completed", "streams": []},
    )


async def test_relay_synthesizes_incomplete_error() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    store, registry = _deps(redis)
    aggregate_id = str(uuid4())
    await registry.register(
        aggregate_id,
        tenant_id=uuid4(),
        user_id=uuid4(),
        intents=["research", "copywriting"],
        meta={"mode": "aggregate", "aggregate_id": aggregate_id},
    )

    async def source() -> AsyncIterator[str]:
        yield encode_sse("token", {"stream_id": "research", "delta": "A"})

    tasks: set[asyncio.Task[None]] = set()
    relay = AggregateStreamRelay(
        source=source(),
        aggregate_id=aggregate_id,
        store=store,
        registry=registry,
        tasks=tasks,
        ping_seconds=1.0,
    )
    frames = [parse_sse_frame(chunk) async for chunk in relay.events()]

    assert [frame[0] for frame in frames if frame is not None] == ["token", "error"]
    stored = await store.read(aggregate_id, block_ms=None)
    assert [event.event for event in stored] == ["token", "error"]
    assert stored[-1].data["code"] == "aggregate_stream_incomplete"
    terminal = await registry.terminal(aggregate_id)
    assert terminal is not None and terminal[0] == "error"
