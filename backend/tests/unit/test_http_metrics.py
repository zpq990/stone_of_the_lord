"""Unit tests for the pure-ASGI HTTP metrics middleware."""

from __future__ import annotations

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask

from app.common import metrics
from app.common.http_metrics import HttpMetricsMiddleware


def _counter(method: str, route: str, status: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_http_requests_total",
            {"method": method, "route": route, "status": status},
        )
        or 0.0
    )


def _duration_count(method: str, route: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_http_request_duration_seconds_count",
            {"method": method, "route": route},
        )
        or 0.0
    )


def _fail() -> None:
    raise RuntimeError("background failure")


def _build_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(HttpMetricsMiddleware)

    @app.get("/items/{item_id}")
    async def get_item(item_id: str) -> dict[str, str]:
        return {"id": item_id}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    @app.get("/background")
    async def background() -> JSONResponse:
        return JSONResponse({}, background=BackgroundTask(_fail))

    return app


def _client(app: FastAPI, *, raise_app_exceptions: bool = True) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def test_route_template_not_raw_path() -> None:
    async with _client(_build_app()) as client:
        before = _counter("GET", "/items/{item_id}", "200")
        response = await client.get("/items/42")
    assert response.status_code == 200
    assert _counter("GET", "/items/{item_id}", "200") == before + 1
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_http_requests_total",
            {"method": "GET", "route": "/items/42", "status": "200"},
        )
        is None
    )


async def test_unknown_route_is_unmatched() -> None:
    async with _client(_build_app()) as client:
        before = _counter("GET", "unmatched", "404")
        response = await client.get("/missing")
    assert response.status_code == 404
    assert _counter("GET", "unmatched", "404") == before + 1


async def test_method_not_allowed_keeps_template() -> None:
    async with _client(_build_app()) as client:
        before = _counter("POST", "/items/{item_id}", "405")
        response = await client.post("/items/42")
    assert response.status_code == 405
    assert _counter("POST", "/items/{item_id}", "405") == before + 1


async def test_unknown_method_is_normalized() -> None:
    async with _client(_build_app()) as client:
        before = _counter("other", "/items/{item_id}", "405")
        response = await client.request("BREW", "/items/42")
    assert response.status_code == 405
    assert _counter("other", "/items/{item_id}", "405") == before + 1


async def test_exception_before_start_counts_one_500() -> None:
    async with _client(_build_app(), raise_app_exceptions=False) as client:
        requests_before = _counter("GET", "/boom", "500")
        duration_before = _duration_count("GET", "/boom")
        response = await client.get("/boom")
    assert response.status_code == 500
    assert _counter("GET", "/boom", "500") == requests_before + 1
    assert _duration_count("GET", "/boom") == duration_before + 1


async def test_background_error_not_double_counted() -> None:
    async with _client(_build_app(), raise_app_exceptions=False) as client:
        ok_before = _counter("GET", "/background", "200")
        error_before = _counter("GET", "/background", "500")
        duration_before = _duration_count("GET", "/background")
        response = await client.get("/background")
    assert response.status_code == 200
    assert _counter("GET", "/background", "200") == ok_before + 1
    assert _counter("GET", "/background", "500") == error_before
    assert _duration_count("GET", "/background") == duration_before + 1


async def test_duration_count_matches_requests() -> None:
    async with _client(_build_app()) as client:
        before = _duration_count("GET", "/items/{item_id}")
        await client.get("/items/7")
    assert _duration_count("GET", "/items/{item_id}") == before + 1
