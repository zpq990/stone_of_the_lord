"""Unit tests for the Prometheus metrics surface."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import create_async_engine

from app.common import metrics
from app.common.http_metrics import HttpMetricsMiddleware
from app.main import create_app

_STATIC_FAMILIES = (
    "stone_task_lease_renewed_total",
    "stone_task_lease_heartbeat_failures_total",
    "stone_task_lease_heartbeat_duration_seconds",
    "stone_task_lease_heartbeat_last_success_timestamp_seconds",
    "stone_task_lease_lost_total",
    "stone_task_reconcile_recovered_total",
    "stone_task_reconcile_failures_total",
    "stone_task_reconcile_cycles_total",
    "stone_task_reconcile_duration_seconds",
    "stone_slot_leases_active",
    "stone_slot_acquire_total",
    "stone_slot_heartbeat_failures_total",
    "stone_slot_heartbeat_duration_seconds",
    "stone_slot_heartbeat_last_success_timestamp_seconds",
    "stone_task_cancel_requests_total",
    "stone_task_cancel_outcomes_total",
    "stone_task_cancel_observed_total",
    "stone_task_cancel_wait_seconds",
    "stone_shutdown_duration_seconds",
    "stone_shutdown_phases_timed_out_total",
    "stone_shutdown_abandoned_tasks_total",
    "stone_instance_same_id_count",
    "stone_instance_duplicate_id_total",
    "stone_instance_guard_failures_total",
    "stone_gateway_requests_total",
    "stone_gateway_request_duration_seconds",
    "stone_gateway_stream_terminal_total",
    "stone_gateway_stream_duration_seconds",
    "stone_gateway_breaker_state",
    "stone_gateway_breaker_rejected_total",
    "stone_gateway_breaker_fail_open_total",
    "stone_rate_limit_rejected_total",
    "stone_rate_limit_fail_open_total",
    "stone_redis_degraded_total",
    "stone_http_requests_total",
    "stone_http_request_duration_seconds",
    "stone_auth_attempts_total",
    "stone_auth_duration_seconds",
    "stone_auth_api_key_cache_total",
    "stone_sse_active_connections",
    "stone_event_publish_total",
    "stone_event_publish_duration_seconds",
    "stone_event_consume_total",
    "stone_event_redeliveries_total",
    "stone_event_fetch_failures_total",
    "stone_event_ack_failures_total",
    "stone_event_delivery_metadata_errors_total",
    "stone_research_deep_runs_total",
    "stone_research_deep_duration_seconds",
    "stone_research_deep_rounds",
    "stone_research_deep_queries_total",
    "stone_search_cache_requests_total",
    "stone_search_cache_errors_total",
    "stone_search_upstream_requests_total",
    "stone_search_upstream_duration_seconds",
)


def test_render_exposes_core_metric_families() -> None:
    text = metrics.render_metrics().decode()
    for name in _STATIC_FAMILIES:
        assert f"# TYPE {name} " in text, name
    assert "stone_db_pool_connections" in text


def test_repeated_app_creation_does_not_reregister_metrics(settings) -> None:
    first = create_app(settings)
    second = create_app(settings)
    # A duplicate collector registration would have raised above.
    assert "/metrics" not in first.openapi()["paths"]
    assert "/metrics" not in second.openapi()["paths"]


async def test_metrics_endpoint_serves_prometheus_text(client) -> None:
    response = await client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "stone_db_pool_connections" in response.text


async def test_db_pool_metric_reports_checked_out_connection(client) -> None:
    response = await client.get("/metrics")
    line = next(
        line
        for line in response.text.splitlines()
        if line.startswith('stone_db_pool_connections{state="checked_out"}')
    )
    assert float(line.rsplit(" ", 1)[1]) >= 1.0


async def test_metrics_endpoint_can_be_disabled(settings) -> None:
    app = create_app(settings.model_copy(update={"metrics_enabled": False}))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/metrics")
    assert response.status_code == 404
    assert "/metrics" not in app.openapi()["paths"]


def test_http_metrics_middleware_follows_enabled_flag(settings) -> None:
    enabled = create_app(settings)
    disabled = create_app(settings.model_copy(update={"metrics_enabled": False}))
    assert any(m.cls is HttpMetricsMiddleware for m in enabled.user_middleware)
    assert not any(m.cls is HttpMetricsMiddleware for m in disabled.user_middleware)


async def test_db_pool_collector_survives_disposed_and_cleared_engine(settings) -> None:
    engine = create_async_engine(settings.database_url)
    await engine.dispose()
    metrics.register_db_pool(engine)
    try:
        text = metrics.render_metrics().decode()
        assert "stone_db_pool_connections" in text
    finally:
        metrics.register_db_pool(None)
    cleared = metrics.render_metrics().decode()
    assert "stone_db_pool_connections{state=" not in cleared
