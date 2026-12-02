"""Cursor (keyset) pagination helpers."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Query

from app.common.errors import ValidationError


@dataclass(frozen=True)
class PageParams:
    limit: int = 20
    cursor: str | None = None
    order_by: str = "-created_at"

    @property
    def descending(self) -> bool:
        return self.order_by.startswith("-")


def page_params(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
    order_by: str = Query(default="-created_at"),
) -> PageParams:
    if order_by not in {"created_at", "-created_at"}:
        raise ValidationError(
            "Unsupported order_by",
            details={"order_by": "must be created_at or -created_at"},
        )
    return PageParams(limit=limit, cursor=cursor, order_by=order_by)


def encode_cursor(created_at: datetime, entity_id: UUID) -> str:
    payload = {
        "v": 1,
        "k": created_at.astimezone(UTC).isoformat(),
        "id": str(entity_id),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padding = "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(cursor + padding)
        payload = json.loads(raw)
        if payload.get("v") != 1:
            raise ValueError("unsupported cursor version")
        created_at = datetime.fromisoformat(payload["k"])
        entity_id = UUID(payload["id"])
    except Exception as exc:
        raise ValidationError("Invalid cursor", details={"cursor": "invalid"}) from exc
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return created_at, entity_id


def page_payload(items: list[object], next_cursor: str | None, has_more: bool) -> dict[str, object]:
    return {"items": items, "nextCursor": next_cursor, "hasMore": has_more}
