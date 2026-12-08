"""Task lease heartbeat for in-process background work."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import update

from app.common import metrics
from app.core.clock import Clock
from app.data_layer.models.generation import AgentTask
from app.data_layer.models.orchestration import OrchestrationRun
from app.data_layer.models.video import VideoTask
from app.db.uow import UowFactory

logger = logging.getLogger(__name__)

_ACTIVE_STATUSES = ("queued", "running")
_ENTITY_LABELS = {
    AgentTask: "agent_task",
    VideoTask: "video_task",
    OrchestrationRun: "orchestration_run",
}


class TaskLeaseHeartbeat:
    """Refresh leases for rows owned by this process."""

    def __init__(
        self,
        uow_factory: UowFactory,
        clock: Clock,
        *,
        owner_id: str,
        ttl_seconds: int,
        interval_seconds: int,
        not_before: datetime | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.clock = clock
        self.owner_id = owner_id
        self.ttl_seconds = ttl_seconds
        self.interval_seconds = interval_seconds
        self.not_before = not_before
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="task-lease-heartbeat")

    async def close(self) -> None:
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            try:
                await self.beat()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("task lease heartbeat failed", exc_info=True)
                metrics.TASK_LEASE_HEARTBEAT_FAILURES.inc()
            await asyncio.sleep(self.interval_seconds)

    async def beat(self) -> int:
        started = time.monotonic()
        now = self.clock.now()
        expires_at = now + timedelta(seconds=self.ttl_seconds)
        renewed: dict[str, int] = {}
        try:
            async with self.uow_factory() as uow:
                for model in (AgentTask, VideoTask, OrchestrationRun):
                    conditions = [
                        model.owner_id == self.owner_id,
                        model.status.in_(_ACTIVE_STATUSES),
                    ]
                    if self.not_before is not None:
                        conditions.append(model.heartbeat_at >= self.not_before)
                    result = await uow.session.execute(
                        update(model)
                        .where(*conditions)
                        .values(lease_expires_at=expires_at, heartbeat_at=now)
                    )
                    renewed[_ENTITY_LABELS[model]] = int(getattr(result, "rowcount", 0) or 0)
                await uow.commit()
        finally:
            metrics.TASK_LEASE_HEARTBEAT_DURATION.observe(time.monotonic() - started)
        metrics.TASK_LEASE_HEARTBEAT_LAST_SUCCESS.set(time.time())
        for entity, count in renewed.items():
            if count:
                metrics.TASK_LEASE_RENEWED.labels(entity=entity).inc(count)
        return sum(renewed.values())
