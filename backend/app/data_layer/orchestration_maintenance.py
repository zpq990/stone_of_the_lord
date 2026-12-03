"""Startup maintenance for in-process orchestration runs."""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.db.uow import UowFactory

logger = logging.getLogger(__name__)


async def reconcile_stale_orchestration_runs(uow_factory: UowFactory) -> int:
    """Mark queued/running orchestration runs and steps failed after a restart.

    Runs execute in-process and cannot survive a restart. This runs before the
    app serves traffic, so it deliberately bypasses tenant/user scoping.
    """
    async with uow_factory() as uow:
        step_result = await uow.session.execute(
            text(
                "UPDATE orchestration_step "
                "SET status = 'failed', error = 'server_restarted', updated_at = now(), "
                "finished_at = COALESCE(finished_at, now()) "
                "WHERE status IN ('queued', 'running')"
            )
        )
        run_result = await uow.session.execute(
            text(
                "UPDATE orchestration_run "
                "SET status = 'failed', error = 'server_restarted', updated_at = now(), "
                "result = COALESCE(result, '{}'::jsonb) || "
                '\'{"error": "server_restarted", "message": "Server restarted"}\'::jsonb '
                "WHERE status IN ('queued', 'running')"
            )
        )
        task_result = await uow.session.execute(
            text(
                "UPDATE agent_task "
                "SET status = 'failed', updated_at = now(), "
                "result = COALESCE(result, '{}'::jsonb) || "
                '\'{"error": "server_restarted", "message": "Server restarted"}\'::jsonb '
                "WHERE type = 'orchestration' AND status IN ('queued', 'running')"
            )
        )
        await uow.commit()
    count = (
        int(getattr(step_result, "rowcount", 0) or 0)
        + int(getattr(run_result, "rowcount", 0) or 0)
        + int(getattr(task_result, "rowcount", 0) or 0)
    )
    if count:
        logger.warning("marked %s stale orchestration rows as failed", count)
    return count
