from __future__ import annotations

from app.common import metrics
from tests.conftest import TestEnv as Env


async def test_cors_exposes_rate_limit_headers(env: Env, client) -> None:
    origin = env.app.state.settings.cors_origin_list[0]
    response = await client.get("/health", headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    exposed = response.headers["access-control-expose-headers"]
    assert "X-Trace-Id" in exposed
    assert "Retry-After" in exposed
    assert "X-RateLimit-Limit" in exposed
    assert "X-RateLimit-Remaining" in exposed


async def test_cors_preflight_is_counted(env: Env, client) -> None:
    origin = env.app.state.settings.cors_origin_list[0]
    labels = {"method": "OPTIONS", "route": "unmatched", "status": "200"}
    before = metrics.REGISTRY.get_sample_value("stone_http_requests_total", labels) or 0.0
    response = await client.options(
        "/api/v1/auth/me",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    assert response.status_code == 200
    assert metrics.REGISTRY.get_sample_value("stone_http_requests_total", labels) == before + 1
