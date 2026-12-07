from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from nats.js.errors import NotFoundError

from app.messaging import nats_bus
from app.messaging.events import Event
from app.messaging.nats_bus import NatsEventBus


def _event(*, event_type: str = "research_report.created") -> Event:
    return Event(
        event_id=uuid4(),
        event_type=event_type,
        aggregate_type=event_type.split(".", 1)[0],
        aggregate_id=uuid4(),
        tenant_id=uuid4(),
        user_id=uuid4(),
        version=1,
        occurred_at=datetime(2026, 12, 7, tzinfo=UTC),
        trace_id=None,
        payload={"id": "x"},
    )


class _Metadata:
    def __init__(self, num_delivered: int) -> None:
        self.num_delivered = num_delivered


class _Msg:
    def __init__(self, data: bytes, num_delivered: int = 1) -> None:
        self.data = data
        self.metadata = _Metadata(num_delivered)
        self.acked = False
        self.naked = False
        self.termed = False

    async def ack(self) -> None:
        self.acked = True

    async def nak(self) -> None:
        self.naked = True

    async def term(self) -> None:
        self.termed = True


class _JetStream:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def publish(
        self,
        subject: str,
        payload: bytes,
        **kwargs: Any,
    ) -> object:
        self.calls.append(
            {"subject": subject, "payload": payload, "headers": kwargs.get("headers")}
        )
        return object()


class _NatsClient:
    def __init__(self) -> None:
        self.max_payload = 1024 * 1024
        self.is_connected = True
        self.drained = False

    async def drain(self) -> None:
        self.drained = True


def _bus(**kwargs: Any) -> NatsEventBus:
    options: dict[str, Any] = {
        "url": "nats://127.0.0.1:9565",
        "stream_name": "TEST_EVENTS",
    }
    options.update(kwargs)
    return NatsEventBus(**options)


async def test_publish_uses_mapped_subject_and_message_id() -> None:
    bus = _bus()
    jetstream = _JetStream()
    bus._js = jetstream  # type: ignore[assignment]
    bus._nc = _NatsClient()  # type: ignore[assignment]
    event = _event()

    await bus.publish(event)

    assert len(jetstream.calls) == 1
    call = jetstream.calls[0]
    assert call["subject"] == "events.research.report.created.v1"
    assert call["headers"] == {"Nats-Msg-Id": str(event.event_id)}
    payload = json.loads(call["payload"])
    assert payload["event_id"] == str(event.event_id)
    assert payload["event_type"] == event.event_type


async def test_dispatch_acks_after_success_and_deduplicates() -> None:
    bus = _bus()
    event = _event()
    message = _Msg(json.dumps(event.to_dict()).encode())
    handled: list[UUID] = []

    async def handler(item: Event) -> None:
        handled.append(item.event_id)

    await bus._dispatch(message, (handler,))
    await bus._dispatch(message, (handler,))

    assert handled == [event.event_id]
    assert message.acked is True


async def test_dispatch_naks_then_terminates_after_max_deliveries() -> None:
    bus = _bus(max_deliver=2)
    event = _event()
    payload = json.dumps(event.to_dict()).encode()

    async def failing(_: Event) -> None:
        raise RuntimeError("index down")

    first = _Msg(payload, num_delivered=1)
    await bus._dispatch(first, (failing,))
    assert first.naked is True
    assert first.termed is False

    second = _Msg(payload, num_delivered=2)
    await bus._dispatch(second, (failing,))
    assert second.termed is True
    assert second.naked is False


async def test_dispatch_terminates_invalid_payload() -> None:
    bus = _bus()
    message = _Msg(b"not-json")

    await bus._dispatch(message, ())

    assert message.termed is True


async def test_ready_tracks_connection_and_close() -> None:
    bus = _bus()
    assert bus.ready() is False

    client = _NatsClient()
    bus._nc = client  # type: ignore[assignment]
    assert bus.ready() is True

    client.is_connected = False
    assert bus.ready() is False

    client.is_connected = True
    await bus.close()
    assert bus.ready() is False
    assert client.drained is True


async def test_subscribe_after_start_is_rejected() -> None:
    bus = _bus()
    bus._started = True

    async def handler(_: Event) -> None:
        return None

    with pytest.raises(RuntimeError):
        bus.subscribe("*", handler)


async def test_start_creates_stream_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Stream:
        def __init__(self) -> None:
            self.created = False
            self.config: Any = None

        async def stream_info(self, name: str) -> object:
            if not self.created:
                raise NotFoundError()
            return object()

        async def add_stream(self, config: Any) -> object:
            self.created = True
            self.config = config
            return object()

    class Client(_NatsClient):
        def __init__(self) -> None:
            super().__init__()
            self.stream = Stream()

        def jetstream(self) -> Stream:
            return self.stream

    client = Client()

    async def fake_connect(*args: Any, **kwargs: Any) -> Client:
        return client

    monkeypatch.setattr(nats_bus.nats, "connect", fake_connect)
    bus = _bus()

    await bus.start()
    await bus.start()

    assert bus.ready() is True
    assert client.stream.created is True
    assert client.stream.config.name == "TEST_EVENTS"
    assert client.stream.config.subjects == ["events.>"]

    await bus.close()
    assert client.drained is True
