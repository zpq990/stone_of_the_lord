"""SSE framing helpers shared by gateway and agents."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from fastapi.responses import StreamingResponse

from app.common import metrics

SSE_MEDIA_TYPE = "text/event-stream; charset=utf-8"


@dataclass(frozen=True)
class SSEEvent:
    event: str
    data: dict[str, Any]


def encode_sse(
    event: str,
    data: dict[str, Any],
    *,
    event_id: str | None = None,
) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    prefix = f"id: {event_id}\n" if event_id else ""
    return f"{prefix}event: {event}\ndata: {payload}\n\n"


def encode_event(event: SSEEvent) -> str:
    return encode_sse(event.event, event.data)


def parse_sse_frame(chunk: str) -> tuple[str, dict[str, Any]] | None:
    """Parse one encoded SSE frame into ``(event, data)``.

    Returns ``None`` when the chunk has no ``event`` line. Non-JSON data is
    treated as an empty payload so callers can still inspect the event name.
    """
    event: str | None = None
    data: str | None = None
    for line in chunk.splitlines():
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data = line[len("data:") :].strip()
    if event is None:
        return None
    payload: dict[str, Any] = {}
    if data:
        try:
            parsed = json.loads(data)
        except (TypeError, ValueError):
            parsed = {}
        if isinstance(parsed, dict):
            payload = parsed
    return event, payload


async def heartbeat(interval: float = 15.0) -> AsyncIterator[str]:
    while True:
        yield encode_sse("ping", {})
        await asyncio.sleep(interval)


async def _tracked(
    source: AsyncIterator[str],
    kind: str,
) -> AsyncIterator[str]:
    # Only count a connection once the client starts consuming the response.
    metrics.SSE_ACTIVE_CONNECTIONS.labels(kind=kind).inc()
    try:
        async for chunk in source:
            yield chunk
    finally:
        metrics.SSE_ACTIVE_CONNECTIONS.labels(kind=kind).dec()


def sse_response(source: AsyncIterator[str], *, kind: str) -> StreamingResponse:
    return StreamingResponse(
        _tracked(source, kind),
        media_type=SSE_MEDIA_TYPE,
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
