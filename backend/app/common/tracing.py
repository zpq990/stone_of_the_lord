"""Pure ASGI trace-id middleware (avoids BaseHTTPMiddleware streaming issues)."""

from __future__ import annotations

from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class TraceMiddleware:
    def __init__(self, app: ASGIApp, header_name: str = "X-Trace-Id") -> None:
        self.app = app
        self.header_name = header_name
        self.header_key = header_name.lower().encode("latin-1")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        trace_id = headers.get(self.header_name) or uuid4().hex
        state = scope.setdefault("state", {})
        state["trace_id"] = trace_id

        async def send_with_trace(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers.append(self.header_name, trace_id)
            await send(message)

        await self.app(scope, receive, send_with_trace)
