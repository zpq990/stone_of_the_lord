"""Periodic lease-aware task reconciliation."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.maintenance import purge_expired_refresh_tokens
from app.common import metrics
from app.data_layer.generation_maintenance import reconcile_stale_generation_tasks
from app.data_layer.orchestration_maintenance import reconcile_stale_orchestration_runs
from app.data_layer.video_maintenance import reconcile_stale_video_jobs
from app.db.uow import UowFactory

logger = logging.getLogger(__name__)

# PostgreSQL advisory locks are scoped to the current database. This key is a
# namespaced constant ("STON") so only this application's maintenance cycles
# contend with each other.
RECONCILE_LOCK_KEY = 0x53544F4E
_JITTER_RATIO = 0.2


class _RandomSource(Protocol):
    def uniform(self, a: float, b: float) -> float: ...


def _next_delay(interval_seconds: float, rng: _RandomSource = random) -> float:
    return interval_seconds * rng.uniform(1 - _JITTER_RATIO, 1 + _JITTER_RATIO)


async def reconcile_stale_tasks(uow_factory: UowFactory) -> int:
    """Run all reconcilers; one failure must not block the others."""
    total = 0
    for kind, reconcile in (
        ("video", reconcile_stale_video_jobs),
        ("orchestration", reconcile_stale_orchestration_runs),
        ("generation", reconcile_stale_generation_tasks),
    ):
        try:
            total += await reconcile(uow_factory)
        except Exception:
            logger.warning("%s task reconciliation failed", kind, exc_info=True)
            metrics.TASK_RECONCILE_FAILURES.labels(kind=kind).inc()
    try:
        purged = await purge_expired_refresh_tokens(uow_factory)
        if purged:
            logger.info("purged %s expired refresh tokens", purged)
    except Exception:
        logger.warning("refresh token purge failed", exc_info=True)
        metrics.TASK_RECONCILE_FAILURES.labels(kind="refresh_token").inc()
    return total


@asynccontextmanager
async def reconciliation_lock(engine: AsyncEngine) -> AsyncIterator[bool]:
    """Hold a transaction-scoped PostgreSQL advisory lock for one cycle.

    ``pg_try_advisory_xact_lock`` is non-blocking and releases automatically
    when the transaction commits, rolls back, or the connection dies. Keeping
    the lock in its own short-lived transaction avoids returning a
    session-level lock to the connection pool.
    """
    async with engine.connect() as connection:
        async with connection.begin():
            acquired = bool(
                await connection.scalar(
                    text("SELECT pg_try_advisory_xact_lock(CAST(:key AS bigint))"),
                    {"key": RECONCILE_LOCK_KEY},
                )
            )
            if acquired:
                # Keep the lock transaction alive for the whole cycle even when
                # the database has an idle-in-transaction timeout configured.
                await connection.execute(text("SET LOCAL idle_in_transaction_session_timeout = 0"))
            yield acquired


async def run_reconcile_cycle(
    engine: AsyncEngine,
    uow_factory: UowFactory,
) -> int | None:
    """Run one reconciliation cycle if this worker wins the advisory lock.

    Returns the reconciled row count, or ``None`` when another worker holds the
    lock. If the lock itself cannot be acquired (DB/pool error), reconciliation
    runs unlocked: the reconcilers are idempotent and skipping recovery is worse
    than a redundant scan.
    """
    async with AsyncExitStack() as stack:
        try:
            acquired = await stack.enter_async_context(reconciliation_lock(engine))
        except Exception:
            logger.warning("reconciliation lock unavailable; running unlocked", exc_info=True)
            metrics.TASK_RECONCILE_CYCLES.labels(result="lock_error").inc()
            with metrics.TASK_RECONCILE_DURATION.time():
                return await reconcile_stale_tasks(uow_factory)
        if not acquired:
            logger.debug("task reconciliation skipped; another worker holds the lock")
            metrics.TASK_RECONCILE_CYCLES.labels(result="skipped").inc()
            return None
        metrics.TASK_RECONCILE_CYCLES.labels(result="executed").inc()
        with metrics.TASK_RECONCILE_DURATION.time():
            return await reconcile_stale_tasks(uow_factory)


async def task_reconcile_loop(
    engine: AsyncEngine,
    uow_factory: UowFactory,
    interval_seconds: int,
    rng: _RandomSource = random,
) -> None:
    while True:
        await asyncio.sleep(_next_delay(interval_seconds, rng))
        try:
            await run_reconcile_cycle(engine, uow_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("task reconcile loop failed", exc_info=True)
