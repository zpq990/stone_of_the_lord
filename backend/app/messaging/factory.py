"""Event bus factory."""

from __future__ import annotations

from app.core.config import Settings
from app.messaging.bus import EventBus
from app.messaging.inprocess import InProcessEventBus
from app.messaging.nats_bus import NatsEventBus


def build_event_bus(settings: Settings) -> EventBus:
    if settings.event_bus_backend == "nats":
        return NatsEventBus(
            url=settings.nats_url,
            stream_name=settings.nats_event_stream,
            subject_prefix=settings.nats_event_subject_prefix,
            retention_seconds=settings.nats_event_retention_seconds,
            max_msgs=settings.nats_event_max_msgs,
            connect_timeout_seconds=settings.nats_connect_timeout_seconds,
            publish_timeout_seconds=settings.nats_publish_timeout_seconds,
            ack_wait_seconds=settings.nats_consumer_ack_wait_seconds,
            max_deliver=settings.nats_consumer_max_deliver,
            max_ack_pending=settings.nats_consumer_max_ack_pending,
            name=settings.instance_id,
        )
    return InProcessEventBus()


__all__ = ["build_event_bus"]
