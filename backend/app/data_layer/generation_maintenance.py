"""Lease-aware maintenance for in-process research/copywriting tasks."""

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


async def reconcile_stale_generation_tasks(uow_factory: UowFactory) -> int:
    """Fail research/copywriting agent tasks whose owner lease expired."""
    async with uow_factory() as uow:
        result = await uow.session.execute(
            text(
                "WITH updated AS ("
                "UPDATE agent_task "
                "SET status = 'failed', updated_at = now(), "
                "result = " + _RESULT_OBJECT + " || "
                "jsonb_build_object('error', " + _ERROR + ", "
                "'message', CASE WHEN lease_expires_at IS NULL "
                "THEN 'Server restarted' ELSE 'Task owner lease expired' END) "
                "WHERE type IN ('research', 'copywriting') "
                "AND status IN ('queued', 'running') AND " + _STALE_LEASE + " "
                "RETURNING result->>'error' AS reason"
                ") SELECT reason, count(*)::int AS recovered FROM updated GROUP BY reason"
            )
        )
        counts = {str(row.reason): int(row.recovered) for row in result.fetchall()}
        await uow.commit()
    total = sum(counts.values())
    for reason, count in counts.items():
        metrics.TASK_RECONCILE_RECOVERED.labels(kind="generation", reason=reason).inc(count)
    if total:
        logger.warning("marked %s stale generation tasks as failed", total)
    return total
