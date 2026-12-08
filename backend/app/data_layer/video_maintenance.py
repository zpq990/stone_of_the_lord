"""Lease-aware maintenance for in-process video jobs."""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.common import metrics
from app.db.uow import UowFactory

logger = logging.getLogger(__name__)

_STALE_LEASE = "(lease_expires_at IS NULL OR lease_expires_at < now())"
_ERROR = "CASE WHEN lease_expires_at IS NULL THEN 'server_restarted' ELSE 'lease_expired' END"
# Result may hold JSON null or a non-object from older rows; only merge into objects.
_RESULT_OBJECT = "(CASE WHEN jsonb_typeof(result) = 'object' THEN result ELSE '{}'::jsonb END)"


async def reconcile_stale_video_jobs(uow_factory: UowFactory) -> int:
    """Fail video jobs whose owner lease expired (or was never set).

    Live leases belong to other workers and must not be touched.
    """
    async with uow_factory() as uow:
        video_result = await uow.session.execute(
            text(
                "WITH updated AS ("
                "UPDATE video_task "
                "SET status = 'failed', error = " + _ERROR + ", updated_at = now() "
                "WHERE status IN ('queued', 'running') AND " + _STALE_LEASE + " "
                "RETURNING error AS reason"
                ") SELECT reason, count(*)::int AS recovered FROM updated GROUP BY reason"
            )
        )
        task_result = await uow.session.execute(
            text(
                "WITH updated AS ("
                "UPDATE agent_task "
                "SET status = 'failed', updated_at = now(), "
                "result = " + _RESULT_OBJECT + " || "
                "jsonb_build_object('error', " + _ERROR + ", "
                "'message', CASE WHEN lease_expires_at IS NULL "
                "THEN 'Server restarted' ELSE 'Task owner lease expired' END) "
                "WHERE type = 'video' AND status IN ('queued', 'running') AND " + _STALE_LEASE + " "
                "RETURNING result->>'error' AS reason"
                ") SELECT reason, count(*)::int AS recovered FROM updated GROUP BY reason"
            )
        )
        counts: dict[str, int] = {}
        for row in (*video_result.fetchall(), *task_result.fetchall()):
            reason = str(row.reason)
            counts[reason] = counts.get(reason, 0) + int(row.recovered)
        await uow.commit()
    count = sum(counts.values())
    for reason, recovered in counts.items():
        metrics.TASK_RECONCILE_RECOVERED.labels(kind="video", reason=reason).inc(recovered)
    if count:
        logger.warning("marked %s stale video job rows as failed", count)
    return count
