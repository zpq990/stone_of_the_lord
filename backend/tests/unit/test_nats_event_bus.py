from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from nats.js.errors import NotFoundError

from app.common import metrics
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


def _sample(name: str, **labels: str) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


async def test_publish_metrics_cover_success_and_drops() -> None:
    bus = _bus()
    bus._nc = _NatsClient()  # type: ignore[assignment]
    bus._js = _JetStream()  # type: ignore[assignment]

    published = _sample("stone_event_publish_total", domain="research", result="published")
    durations = _sample("stone_event_publish_duration_seconds_count", domain="research")
    await bus.publish(_event())
    assert (
        _sample("stone_event_publish_total", domain="research", result="published") == published + 1
    )
    assert _sample("stone_event_publish_duration_seconds_count", domain="research") == durations + 1

    not_started = _sample(
        "stone_event_publish_total", domain="research", result="dropped_not_started"
    )
    await _bus().publish(_event())
    assert (
        _sample(
            "stone_event_publish_total",
            domain="research",
            result="dropped_not_started",
        )
        == not_started + 1
    )

    small = _bus()
    small._nc = _NatsClient()  # type: ignore[assignment]
    small._nc.max_payload = 1
    small._js = _JetStream()  # type: ignore[assignment]
    oversized = _sample("stone_event_publish_total", domain="research", result="dropped_oversized")
    await small.publish(_event())
    assert (
        _sample(
            "stone_event_publish_total",
            domain="research",
            result="dropped_oversized",
        )
        == oversized + 1
    )


async def test_publish_metrics_record_timeout() -> None:
    class SlowJetStream(_JetStream):
        async def publish(self, subject: str, payload: bytes, **kwargs: Any) -> object:
            await asyncio.sleep(0.05)
            return object()

    bus = _bus(publish_timeout_seconds=0.01)
    bus._nc = _NatsClient()  # type: ignore[assignment]
    bus._js = SlowJetStream()  # type: ignore[assignment]
    before = _sample("stone_event_publish_total", domain="research", result="timeout")
    await bus.publish(_event())
    assert _sample("stone_event_publish_total", domain="research", result="timeout") == before + 1


async def test_dispatch_metrics_track_terminal_results() -> None:
    bus = _bus()
    event = _event()
    payload = json.dumps(event.to_dict()).encode()

    success = _sample("stone_event_consume_total", domain="research", result="success")
    message = _Msg(payload)
    await bus._dispatch(message, ())
    assert _sample("stone_event_consume_total", domain="research", result="success") == success + 1

    duplicate = _sample("stone_event_consume_total", domain="research", result="duplicate")
    await bus._dispatch(_Msg(payload), ())
    assert (
        _sample("stone_event_consume_total", domain="research", result="duplicate") == duplicate + 1
    )

    invalid = _sample("stone_event_consume_total", domain="other", result="invalid_payload")
    await bus._dispatch(_Msg(b"not-json"), ())
    assert (
        _sample("stone_event_consume_total", domain="other", result="invalid_payload")
        == invalid + 1
    )


async def test_dispatch_metrics_track_nak_term_and_redelivery() -> None:
    bus = _bus(max_deliver=2)

    async def failing(_: Event) -> None:
        raise RuntimeError("index down")

    payload = json.dumps(_event().to_dict()).encode()
    nak = _sample("stone_event_consume_total", domain="research", result="handler_error_nak")
    redeliveries = _sample("stone_event_redeliveries_total", domain="research")
    await bus._dispatch(_Msg(payload, num_delivered=1), (failing,))
    assert (
        _sample("stone_event_consume_total", domain="research", result="handler_error_nak")
        == nak + 1
    )

    term = _sample("stone_event_consume_total", domain="research", result="handler_error_term")
    await bus._dispatch(_Msg(payload, num_delivered=2), (failing,))
    assert (
        _sample("stone_event_consume_total", domain="research", result="handler_error_term")
        == term + 1
    )
    assert _sample("stone_event_redeliveries_total", domain="research") == redeliveries + 1


async def test_metadata_failure_naks_instead_of_terminating() -> None:
    class BrokenMetadataMsg(_Msg):
        @property
        def metadata(self) -> Any:
            raise RuntimeError("metadata unavailable")

        @metadata.setter
        def metadata(self, value: Any) -> None:
            return None

    bus = _bus(max_deliver=5)

    async def failing(_: Event) -> None:
        raise RuntimeError("index down")

    errors = _sample("stone_event_delivery_metadata_errors_total")
    message = BrokenMetadataMsg(json.dumps(_event().to_dict()).encode())
    await bus._dispatch(message, (failing,))
    assert _sample("stone_event_delivery_metadata_errors_total") == errors + 1
    assert message.naked is True
    assert message.termed is False


async def test_ack_failure_is_counted_without_failing_dispatch() -> None:
    class FailingAckMsg(_Msg):
        async def ack(self) -> None:
            raise RuntimeError("ack failed")

    bus = _bus()
    failures = _sample("stone_event_ack_failures_total", op="ack")
    await bus._dispatch(FailingAckMsg(json.dumps(_event().to_dict()).encode()), ())
    assert _sample("stone_event_ack_failures_total", op="ack") == failures + 1


async def test_fetch_failure_keeps_consumer_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FlakySubscription:
        def __init__(self) -> None:
            self.calls = 0

        async def fetch(self, batch: int, **kwargs: Any) -> list[Any]:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("connection reset")
            raise asyncio.CancelledError

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(nats_bus.asyncio, "sleep", no_sleep)
    bus = _bus()
    bus._nc = _NatsClient()  # type: ignore[assignment]
    failures = _sample("stone_event_fetch_failures_total")

    with pytest.raises(asyncio.CancelledError):
        await bus._consume(FlakySubscription(), "events.research.report.created.v1")  # type: ignore[arg-type]

    assert _sample("stone_event_fetch_failures_total") == failures + 1
