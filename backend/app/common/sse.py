"""SSE framing helpers shared by gateway and agents."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from fastapi.responses import StreamingResponse

SSE_MEDIA_TYPE = "text/event-stream; charset=utf-8"


@dataclass(frozen=True)
class SSEEvent:
    event: str
    data: dict[str, Any]


def encode_sse(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


def encode_event(event: SSEEvent) -> str:
    return encode_sse(event.event, event.data)


async def heartbeat(interval: float = 15.0) -> AsyncIterator[str]:
    while True:
        yield encode_sse("ping", {})
        await asyncio.sleep(interval)


def sse_response(source: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(
        source,
        media_type=SSE_MEDIA_TYPE,
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
