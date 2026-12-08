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
