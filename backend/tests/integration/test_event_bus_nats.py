from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from uuid import uuid4

import nats
import pytest
from nats.js.errors import NotFoundError

from app.messaging.events import Event
from app.messaging.nats_bus import NatsEventBus

NATS_URL = os.getenv("STONE_TEST_NATS_URL")

pytestmark = pytest.mark.skipif(
    not NATS_URL,
    reason="STONE_TEST_NATS_URL is not configured",
)


def _event() -> Event:
    return Event(
        event_id=uuid4(),
        event_type="research_report.created",
        aggregate_type="research_report",
        aggregate_id=uuid4(),
        tenant_id=uuid4(),
        user_id=uuid4(),
        version=1,
        occurred_at=datetime(2026, 12, 7, tzinfo=UTC),
        trace_id=None,
        payload={"id": "x"},
    )


def _bus(stream: str, name: str, **kwargs: object) -> NatsEventBus:
    assert NATS_URL is not None
    options: dict[str, object] = {
        "url": NATS_URL,
        "stream_name": stream,
        # A unique prefix avoids subject overlap with other streams on the
        # same server (NATS requires stream subjects to be disjoint).
        "subject_prefix": f"test_{stream.lower()}",
        "ack_wait_seconds": 1,
        "max_deliver": 3,
        "fetch_timeout_seconds": 0.2,
        "batch_size": 5,
        "name": name,
    }
    options.update(kwargs)
    return NatsEventBus(**options)  # type: ignore[arg-type]


async def _delete_stream(stream: str) -> None:
    assert NATS_URL is not None
    client = await nats.connect(NATS_URL)
    try:
        await client.jetstream().delete_stream(stream)
    except NotFoundError:
        pass
    finally:
        await client.close()


async def _wait_for(predicate: object, timeout_seconds: float = 5.0) -> None:
    async def poll() -> None:
        while not predicate():  # type: ignore[operator]  # noqa: ASYNC110
            await asyncio.sleep(0.02)

    await asyncio.wait_for(poll(), timeout=timeout_seconds)


async def test_two_workers_process_each_event_once() -> None:
    stream = f"STONE_TEST_{uuid4().hex}"
    first = _bus(stream, "test-a")
    second = _bus(stream, "test-b")
    seen: list[str] = []

    async def handler(event: Event) -> None:
        seen.append(str(event.event_id))

    first.subscribe("*", handler)
    second.subscribe("*", handler)
    try:
        await first.start()
        await second.start()
        event = _event()
        await first.publish(event)
        await _wait_for(lambda: seen)
        await asyncio.sleep(0.3)
        assert seen == [str(event.event_id)]
    finally:
        await first.close()
        await second.close()
        await _delete_stream(stream)


async def test_event_published_while_offline_is_delivered_later() -> None:
    stream = f"STONE_TEST_{uuid4().hex}"
    producer = _bus(stream, "test-producer")
    consumer = _bus(stream, "test-consumer")
    seen: list[str] = []

    async def handler(event: Event) -> None:
        seen.append(str(event.event_id))

    try:
        await producer.start()
        event = _event()
        await producer.publish(event)
        await producer.close()

        consumer.subscribe("*", handler)
        await consumer.start()
        await _wait_for(lambda: seen)
        assert seen == [str(event.event_id)]
    finally:
        await producer.close()
        await consumer.close()
        await _delete_stream(stream)


async def test_failed_handler_is_redelivered_then_succeeds() -> None:
    stream = f"STONE_TEST_{uuid4().hex}"
    bus = _bus(stream, "test-retry")
    calls: list[str] = []

    async def handler(event: Event) -> None:
        calls.append(str(event.event_id))
        if len(calls) == 1:
            raise RuntimeError("temporary index failure")

    bus.subscribe("*", handler)
    try:
        await bus.start()
        event = _event()
        await bus.publish(event)
        await _wait_for(lambda: len(calls) >= 2)
        assert calls == [str(event.event_id), str(event.event_id)]

        second = _event()
        await bus.publish(second)
        await _wait_for(lambda: str(second.event_id) in calls)
    finally:
        await bus.close()
        await _delete_stream(stream)


async def test_close_stops_consumer() -> None:
    stream = f"STONE_TEST_{uuid4().hex}"
    bus = _bus(stream, "test-close")

    async def handler(_: Event) -> None:
        return None

    bus.subscribe("*", handler)
    await bus.start()
    assert bus.ready() is True

    await bus.close()
    assert bus.ready() is False
    await _delete_stream(stream)
