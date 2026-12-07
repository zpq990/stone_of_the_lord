from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.messaging.events import Event


def test_event_round_trips_through_dict() -> None:
    event = Event(
        event_id=uuid4(),
        event_type="research_report.created",
        aggregate_type="research_report",
        aggregate_id=uuid4(),
        tenant_id=uuid4(),
        user_id=uuid4(),
        version=2,
        occurred_at=datetime(2026, 12, 7, 8, 30, tzinfo=UTC),
        trace_id="trace-123",
        payload={"id": "x", "title": "标题"},
    )

    restored = Event.from_dict(event.to_dict())

    assert restored == event
    assert restored.payload == {"id": "x", "title": "标题"}


def test_event_from_dict_handles_missing_trace_id() -> None:
    event = Event(
        event_id=uuid4(),
        event_type="customer_card.created",
        aggregate_type="customer_card",
        aggregate_id=uuid4(),
        tenant_id=uuid4(),
        user_id=uuid4(),
        version=1,
        occurred_at=datetime(2026, 12, 7, tzinfo=UTC),
        trace_id=None,
        payload={},
    )

    restored = Event.from_dict(event.to_dict())

    assert restored.trace_id is None
