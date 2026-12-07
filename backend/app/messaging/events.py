"""Domain event envelope (snake_case, matches design §12.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Event:
    event_id: UUID
    event_type: str
    aggregate_type: str
    aggregate_id: UUID
    tenant_id: UUID
    user_id: UUID
    version: int
    occurred_at: datetime
    trace_id: str | None
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": str(self.event_id),
            "event_type": self.event_type,
            "aggregate_type": self.aggregate_type,
            "aggregate_id": str(self.aggregate_id),
            "tenant_id": str(self.tenant_id),
            "user_id": str(self.user_id),
            "version": self.version,
            "occurred_at": self.occurred_at.isoformat(),
            "trace_id": self.trace_id,
            "payload": self.payload,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Event:
        trace_id = data.get("trace_id")
        return cls(
            event_id=UUID(str(data["event_id"])),
            event_type=str(data["event_type"]),
            aggregate_type=str(data["aggregate_type"]),
            aggregate_id=UUID(str(data["aggregate_id"])),
            tenant_id=UUID(str(data["tenant_id"])),
            user_id=UUID(str(data["user_id"])),
            version=int(data["version"]),
            occurred_at=datetime.fromisoformat(str(data["occurred_at"])),
            trace_id=None if trace_id is None else str(trace_id),
            payload=dict(data["payload"]),
        )
