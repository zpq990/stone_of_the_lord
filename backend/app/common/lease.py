"""Task lease helpers (no ORM dependency)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def lease_fields(*, owner_id: str, ttl_seconds: int, now: datetime) -> dict[str, Any]:
    """System-managed fields written when an in-process task starts."""
    return {
        "owner_id": owner_id,
        "lease_expires_at": now + timedelta(seconds=ttl_seconds),
        "heartbeat_at": now,
    }
