"""Startup maintenance for in-process video jobs."""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.db.uow import UowFactory

logger = logging.getLogger(__name__)


async def reconcile_stale_video_jobs(uow_factory: UowFactory) -> int:
    """Mark queued/running video jobs failed after a restart.

    Video jobs run in-process and cannot survive a restart. This runs before
    the app serves traffic, so it deliberately bypasses tenant/user scoping.
    """
    async with uow_factory() as uow:
        video_result = await uow.session.execute(
            text(
                "UPDATE video_task "
                "SET status = 'failed', error = 'server_restarted', updated_at = now() "
                "WHERE status IN ('queued', 'running')"
            )
        )
        task_result = await uow.session.execute(
            text(
                "UPDATE agent_task "
                "SET status = 'failed', updated_at = now(), "
                "result = COALESCE(result, '{}'::jsonb) || "
                '\'{"error": "server_restarted", "message": "Server restarted"}\'::jsonb '
                "WHERE type = 'video' AND status IN ('queued', 'running')"
            )
        )
        await uow.commit()
    count = int(getattr(video_result, "rowcount", 0) or 0) + int(
        getattr(task_result, "rowcount", 0) or 0
    )
    if count:
        logger.warning("marked %s stale video job rows as failed", count)
    return count
