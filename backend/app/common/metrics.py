"""Prometheus metrics for multi-worker operations.

The collectors live on a dedicated registry that is populated once at import
time. ``create_app`` is called repeatedly by tests and the OpenAPI exporter, so
registering metrics per application would raise duplicate-timeseries errors.

Each API process owns its counters and gauges; the deployment model is one
uvicorn process per port, scraped per instance. Prometheus multiprocess mode is
intentionally not enabled: the custom DB-pool collector is process-local.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from prometheus_client.metrics_core import GaugeMetricFamily
from sqlalchemy.pool import QueuePool

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

REGISTRY = CollectorRegistry(auto_describe=True)

APP_INFO = Gauge(
    "stone_app_info",
    "Process build information (one series per instance id).",
    ["instance"],
    registry=REGISTRY,
)


def set_instance_info(instance_id: str) -> None:
    APP_INFO.labels(instance=instance_id).set(1)


# Task ownership leases (data_layer/leases.py, data_layer/repository.py).
TASK_LEASE_RENEWED = Counter(
    "stone_task_lease_renewed_total",
    "Task rows whose owner lease was renewed.",
    ["entity"],
    registry=REGISTRY,
)
TASK_LEASE_HEARTBEAT_FAILURES = Counter(
    "stone_task_lease_heartbeat_failures_total",
    "Task lease heartbeat cycles that raised.",
    registry=REGISTRY,
)
TASK_LEASE_LOST = Counter(
    "stone_task_lease_lost_total",
    "Fenced writes rejected because the caller no longer owns the row.",
    ["entity"],
    registry=REGISTRY,
)
TASK_LEASE_HEARTBEAT_DURATION = Histogram(
    "stone_task_lease_heartbeat_duration_seconds",
    "Wall time of one task-lease heartbeat cycle.",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
    registry=REGISTRY,
)
TASK_LEASE_HEARTBEAT_LAST_SUCCESS = Gauge(
    "stone_task_lease_heartbeat_last_success_timestamp_seconds",
    "Unix time of the last successful task-lease heartbeat.",
    registry=REGISTRY,
)

# Lease-aware reconciliation (data_layer/task_maintenance.py).
TASK_RECONCILE_RECOVERED = Counter(
    "stone_task_reconcile_recovered_total",
    "Stale task rows marked failed by reconciliation.",
    ["kind", "reason"],
    registry=REGISTRY,
)
TASK_RECONCILE_FAILURES = Counter(
    "stone_task_reconcile_failures_total",
    "Reconciler invocations that raised.",
    ["kind"],
    registry=REGISTRY,
)
TASK_RECONCILE_CYCLES = Counter(
    "stone_task_reconcile_cycles_total",
    "Reconciliation cycles by result.",
    ["result"],
    registry=REGISTRY,
)
TASK_RECONCILE_DURATION = Histogram(
    "stone_task_reconcile_duration_seconds",
    "Wall time spent running the reconcilers in one cycle.",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)

# Redis concurrency-slot leases (agents/generation.py).
SLOT_LEASES_ACTIVE = Gauge(
    "stone_slot_leases_active",
    "Concurrency-slot leases held by this process.",
    ["resource"],
    registry=REGISTRY,
)
SLOT_ACQUIRE = Counter(
    "stone_slot_acquire_total",
    "Concurrency-slot acquisition requests by result (requests, not slots).",
    ["resource", "result"],
    registry=REGISTRY,
)
SLOT_HEARTBEAT_FAILURES = Counter(
    "stone_slot_heartbeat_failures_total",
    "Slot lease heartbeat cycles that raised.",
    registry=REGISTRY,
)
SLOT_HEARTBEAT_DURATION = Histogram(
    "stone_slot_heartbeat_duration_seconds",
    "Wall time of one slot-lease heartbeat cycle.",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
    registry=REGISTRY,
)
SLOT_HEARTBEAT_LAST_SUCCESS = Gauge(
    "stone_slot_heartbeat_last_success_timestamp_seconds",
    "Unix time of the last successful slot renewal; no-slot cycles do not update it.",
    registry=REGISTRY,
)

# Cooperative cancellation (common/cancellation.py callers).
TASK_CANCEL_REQUESTS = Counter(
    "stone_task_cancel_requests_total",
    "Cancellation endpoint requests by outcome of writing the signal.",
    ["type", "result"],
    registry=REGISTRY,
)
TASK_CANCEL_OUTCOMES = Counter(
    "stone_task_cancel_outcomes_total",
    "Observed terminal state after a cancellation request.",
    ["type", "outcome"],
    registry=REGISTRY,
)
TASK_CANCEL_OBSERVED = Counter(
    "stone_task_cancel_observed_total",
    "Cancellation signals consumed by the worker that owns the task.",
    ["type"],
    registry=REGISTRY,
)
TASK_CANCEL_WAIT = Histogram(
    "stone_task_cancel_wait_seconds",
    "Seconds the cancel endpoint waited for the owning worker.",
    ["type"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0),
    registry=REGISTRY,
)

# Graceful shutdown (common/shutdown.py). These are forensic/test metrics: the
# HTTP listener is normally closed before lifespan shutdown, so Prometheus may
# not be able to scrape them in production.
SHUTDOWN_DURATION = Histogram(
    "stone_shutdown_duration_seconds",
    "Wall time of one bounded shutdown step.",
    ["component"],
    buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)
SHUTDOWN_PHASES_TIMED_OUT = Counter(
    "stone_shutdown_phases_timed_out_total",
    "Shutdown steps that exceeded their non-zero budget.",
    ["component"],
    registry=REGISTRY,
)
SHUTDOWN_ABANDONED_TASKS = Counter(
    "stone_shutdown_abandoned_tasks_total",
    "Tasks abandoned after their bounded shutdown wait.",
    ["component"],
    registry=REGISTRY,
)

# Instance identity guard (common/instance_guard.py). The ZSET is scoped to one
# instance id; a value above 1 means two live processes share STONE_INSTANCE_ID.
INSTANCE_SAME_ID_COUNT = Gauge(
    "stone_instance_same_id_count",
    "Live processes currently sharing this process's STONE_INSTANCE_ID.",
    registry=REGISTRY,
)
INSTANCE_DUPLICATE_ID = Counter(
    "stone_instance_duplicate_id_total",
    "Instance-guard cycles that observed another live process with the same id.",
    registry=REGISTRY,
)
INSTANCE_GUARD_FAILURES = Counter(
    "stone_instance_guard_failures_total",
    "Instance-guard cycles that raised while talking to Redis.",
    registry=REGISTRY,
)

# Gateway dispatch (orchestration/pipeline.py). Request duration stops when the
# response is ready; stream lifetime is tracked separately.
GATEWAY_REQUESTS = Counter(
    "stone_gateway_requests_total",
    "Gateway dispatch requests by resolved intent, route layer, mode and result.",
    ["intent", "layer", "mode", "result"],
    registry=REGISTRY,
)
GATEWAY_REQUEST_DURATION = Histogram(
    "stone_gateway_request_duration_seconds",
    "Wall time from routing decision to dispatch response (stream body excluded).",
    ["intent", "mode"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)
GATEWAY_STREAM_TERMINAL = Counter(
    "stone_gateway_stream_terminal_total",
    "Gateway single-intent SSE streams by terminal outcome.",
    ["intent", "result"],
    registry=REGISTRY,
)
GATEWAY_STREAM_DURATION = Histogram(
    "stone_gateway_stream_duration_seconds",
    "Wall time from first to last chunk of a gateway SSE stream.",
    ["intent"],
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0),
    registry=REGISTRY,
)
GATEWAY_BREAKER_STATE = Gauge(
    "stone_gateway_breaker_state",
    "Last observed breaker state (0=closed, 1=half_open, 2=open).",
    ["intent"],
    registry=REGISTRY,
)
GATEWAY_BREAKER_REJECTED = Counter(
    "stone_gateway_breaker_rejected_total",
    "Dispatch attempts rejected by an open breaker or exhausted probe.",
    ["intent"],
    registry=REGISTRY,
)
GATEWAY_BREAKER_FAIL_OPEN = Counter(
    "stone_gateway_breaker_fail_open_total",
    "Redis breaker operations that failed open or dropped their update.",
    ["intent", "op"],
    registry=REGISTRY,
)

# Fixed-window rate limiting (common/rate_limit.py callers).
RATE_LIMIT_REJECTED = Counter(
    "stone_rate_limit_rejected_total",
    "Requests rejected by the fixed-window rate limiter.",
    ["scope"],
    registry=REGISTRY,
)
RATE_LIMIT_FAIL_OPEN = Counter(
    "stone_rate_limit_fail_open_total",
    "Rate-limit checks that could not reach Redis and were allowed.",
    ["scope", "op"],
    registry=REGISTRY,
)
REDIS_DEGRADED = Counter(
    "stone_redis_degraded_total",
    "Redis connectivity/timeout failures handled by a degradation path.",
    ["component", "op"],
    registry=REGISTRY,
)

# HTTP surface (common/http_metrics.py). Duration stops at http.response.start,
# so stream bodies are excluded; route is the Starlette path template.
HTTP_REQUESTS = Counter(
    "stone_http_requests_total",
    "Completed HTTP requests by method, route template and status.",
    ["method", "route", "status"],
    registry=REGISTRY,
)
HTTP_REQUEST_DURATION = Histogram(
    "stone_http_request_duration_seconds",
    "Wall time from request entry to response start (stream body excluded).",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
    registry=REGISTRY,
)

# Token introspection (auth/service.py introspect, auth/deps.py extract_token).
AUTH_ATTEMPTS = Counter(
    "stone_auth_attempts_total",
    "Token introspection attempts by credential kind and outcome.",
    ["method", "result"],
    registry=REGISTRY,
)
AUTH_DURATION = Histogram(
    "stone_auth_duration_seconds",
    "Wall time of one token introspection (JWT decode or API-key lookup).",
    ["method"],
    buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
    registry=REGISTRY,
)
AUTH_API_KEY_CACHE = Counter(
    "stone_auth_api_key_cache_total",
    "API-key introspection cache outcome; exactly one label per lookup.",
    ["result"],
    registry=REGISTRY,
)
# Refresh-token families (auth/service.py). Rotation is normal; reuse outside
# the grace window revokes the whole family and is a security signal.
REFRESH_TOKEN_ROTATIONS = Counter(
    "stone_refresh_token_rotations_total",
    "Successful refresh-token rotations.",
    registry=REGISTRY,
)
REFRESH_TOKEN_REUSE = Counter(
    "stone_refresh_token_reuse_total",
    "Refresh tokens replayed after rotation outside the grace window; family revoked.",
    registry=REGISTRY,
)

# SSE connections (common/sse.py). Counts HTTP consumers only; detached
# aggregate producers are not connections.
SSE_ACTIVE_CONNECTIONS = Gauge(
    "stone_sse_active_connections",
    "SSE responses currently being consumed by an HTTP client.",
    ["kind"],
    registry=REGISTRY,
)

# NATS JetStream event bus (messaging/nats_bus.py).
EVENT_PUBLISH = Counter(
    "stone_event_publish_total",
    "Event publish attempts by domain and result.",
    ["domain", "result"],
    registry=REGISTRY,
)
EVENT_PUBLISH_DURATION = Histogram(
    "stone_event_publish_duration_seconds",
    "Wall time of a JetStream publish call.",
    ["domain"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
    registry=REGISTRY,
)
EVENT_CONSUME = Counter(
    "stone_event_consume_total",
    "Consumed event messages by domain and terminal result.",
    ["domain", "result"],
    registry=REGISTRY,
)
EVENT_REDELIVERIES = Counter(
    "stone_event_redeliveries_total",
    "Event dispatches with num_delivered greater than one.",
    ["domain"],
    registry=REGISTRY,
)
EVENT_FETCH_FAILURES = Counter(
    "stone_event_fetch_failures_total",
    "Consumer fetch attempts that raised while the bus was not closing.",
    registry=REGISTRY,
)
EVENT_ACK_FAILURES = Counter(
    "stone_event_ack_failures_total",
    "Ack/nak/term calls that raised.",
    ["op"],
    registry=REGISTRY,
)
EVENT_DELIVERY_METADATA_ERRORS = Counter(
    "stone_event_delivery_metadata_errors_total",
    "Deliveries whose JetStream metadata could not be read.",
    registry=REGISTRY,
)

# Deep research graph (agents/research/service.py, graph.py).
RESEARCH_DEEP_RUNS = Counter(
    "stone_research_deep_runs_total",
    "Deep research attempts by terminal result.",
    ["result"],
    registry=REGISTRY,
)
RESEARCH_DEEP_DURATION = Histogram(
    "stone_research_deep_duration_seconds",
    "Wall time of the deep research graph.",
    ["result"],
    buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0),
    registry=REGISTRY,
)
RESEARCH_DEEP_ROUNDS = Histogram(
    "stone_research_deep_rounds",
    "Search rounds completed by the deep research graph.",
    buckets=(0.5, 1.0, 2.0, 3.0),
    registry=REGISTRY,
)
RESEARCH_DEEP_QUERIES = Counter(
    "stone_research_deep_queries_total",
    "Search queries issued by deep research, split by planning phase.",
    ["phase"],
    registry=REGISTRY,
)

# Search tool cache and upstream (tools/search/cache.py, tool.py).
SEARCH_CACHE_REQUESTS = Counter(
    "stone_search_cache_requests_total",
    "Search tool invocations by cache result.",
    ["result"],
    registry=REGISTRY,
)
SEARCH_CACHE_ERRORS = Counter(
    "stone_search_cache_errors_total",
    "Search cache operations that raised or found an undecodable entry.",
    ["op"],
    registry=REGISTRY,
)
SEARCH_UPSTREAM_REQUESTS = Counter(
    "stone_search_upstream_requests_total",
    "Search provider calls by result (cache hits are excluded).",
    ["result"],
    registry=REGISTRY,
)
SEARCH_UPSTREAM_DURATION = Histogram(
    "stone_search_upstream_duration_seconds",
    "Wall time of a search provider call.",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)

_db_engine: AsyncEngine | None = None


def register_db_pool(engine: AsyncEngine | None) -> None:
    """Point the pool collector at the engine owned by the current app.

    Pass ``None`` on shutdown (and when metrics are disabled) so a disposed
    engine is never read during a scrape.
    """
    global _db_engine
    _db_engine = engine


class _DbPoolCollector:
    """Read SQLAlchemy pool state at scrape time (process-local)."""

    def collect(self) -> Iterable[GaugeMetricFamily]:
        family = GaugeMetricFamily(
            "stone_db_pool_connections",
            "SQLAlchemy connection pool state for this process.",
            labels=["state"],
        )
        engine = _db_engine
        if engine is None:
            return [family]
        try:
            pool = engine.pool
            if not isinstance(pool, QueuePool):
                return [family]
            for state, read in (
                ("checked_out", pool.checkedout),
                ("checked_in", pool.checkedin),
                ("size", pool.size),
            ):
                family.add_metric([state], float(read()))
        except Exception:  # pragma: no cover - pool disposed mid-scrape
            return [family]
        return [family]


REGISTRY.register(_DbPoolCollector())


def render_metrics() -> bytes:
    return generate_latest(REGISTRY)


def metrics_content_type() -> str:
    return CONTENT_TYPE_LATEST
