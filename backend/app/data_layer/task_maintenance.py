"""Periodic lease-aware task reconciliation."""

from __future__ import annotations

import asyncio
import logging

from app.data_layer.generation_maintenance import reconcile_stale_generation_tasks
from app.data_layer.orchestration_maintenance import reconcile_stale_orchestration_runs
from app.data_layer.video_maintenance import reconcile_stale_video_jobs
from app.db.uow import UowFactory

logger = logging.getLogger(__name__)


async def reconcile_stale_tasks(uow_factory: UowFactory) -> int:
    """Run all reconcilers; one failure must not block the others."""
    total = 0
    for reconcile in (
        reconcile_stale_video_jobs,
        reconcile_stale_orchestration_runs,
        reconcile_stale_generation_tasks,
    ):
        try:
            total += await reconcile(uow_factory)
        except Exception:
            logger.warning("task reconciliation failed", exc_info=True)
    return total


async def task_reconcile_loop(uow_factory: UowFactory, interval_seconds: int) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await reconcile_stale_tasks(uow_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("task reconcile loop failed", exc_info=True)
