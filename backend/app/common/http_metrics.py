"""Pure ASGI HTTP metrics middleware (avoids BaseHTTPMiddleware streaming issues)."""

from __future__ import annotations

import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.common import metrics

UNMATCHED_ROUTE = "unmatched"
_KNOWN_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})


def _method_label(method: str) -> str:
    return method if method in _KNOWN_METHODS else "other"


def _route_label(scope: Scope) -> str:
    route: object = scope.get("route")
    if route is None:
        return UNMATCHED_ROUTE
    # path_format strips path converters such as {file_path:path}.
    template = getattr(route, "path_format", None)
    if isinstance(template, str) and template:
        return template
    path = getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path
    return UNMATCHED_ROUTE


class HttpMetricsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = _method_label(scope["method"])
        started = time.monotonic()
        recorded = False

        def observe(status: int) -> None:
            nonlocal recorded
            if recorded:
                # Response already started; a background task or body-send
                # failure must not create a phantom second request sample.
                return
            recorded = True
            route = _route_label(scope)
            metrics.HTTP_REQUESTS.labels(method=method, route=route, status=str(status)).inc()
            metrics.HTTP_REQUEST_DURATION.labels(method=method, route=route).observe(
                time.monotonic() - started
            )

        async def send_with_metrics(message: Message) -> None:
            if message["type"] == "http.response.start":
                observe(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_with_metrics)
        except Exception:
            # No response.start was sent; ServerErrorMiddleware (outside this
            # middleware) produces the 500 response.
            observe(500)
            raise
