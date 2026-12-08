"""Instance identity guard.

Each process records a short-lived member (its random boot id) in a Redis ZSET
keyed by ``STONE_INSTANCE_ID``. A second live member means two processes share
the same owner id, which breaks lease fencing: both would renew the same rows
and each could overwrite the other's writes.

The guard only *detects* the conflict. Startup is never blocked, because a stale
member from a crashed process (or a fast restart within the TTL) would otherwise
prevent a legitimate boot.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from redis.asyncio import Redis

from app.common import metrics

logger = logging.getLogger(__name__)

_KEY_PREFIX = "instance:live:v1:"


def _key(instance_id: str) -> str:
    return f"{_KEY_PREFIX}{instance_id}"


class InstancePresence:
    """Keep this process's presence marker alive and report duplicate ids."""

    def __init__(
        self,
        redis: Redis,
        *,
        instance_id: str,
        ttl_seconds: int,
        interval_seconds: int,
        boot_id: str | None = None,
    ) -> None:
        self.redis = redis
        self.instance_id = instance_id
        self.ttl_seconds = ttl_seconds
        self.interval_seconds = interval_seconds
        self.boot_id = boot_id or uuid.uuid4().hex
        self._task: asyncio.Task[None] | None = None
        self._warned = False

    async def start(self) -> None:
        # The first touch happens inside the loop so an unreachable Redis can
        # never delay or fail startup.
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="instance-guard")

    async def close(self) -> None:
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        try:
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.zrem(_key(self.instance_id), self.boot_id)
                await pipe.execute()
        except Exception:  # pragma: no cover - best-effort cleanup
            logger.debug("instance guard cleanup failed", exc_info=True)
        metrics.INSTANCE_SAME_ID_COUNT.set(0)

    async def _loop(self) -> None:
        while True:
            try:
                await self.touch()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("instance guard cycle failed", exc_info=True)
                metrics.INSTANCE_GUARD_FAILURES.inc()
            await asyncio.sleep(self.interval_seconds)

    async def touch(self) -> int:
        """Refresh this process's marker; return the number of live members.

        Uses Redis ``TIME`` so all writers share one clock. Raises on Redis
        errors; callers decide whether that is fatal (it is not, at startup).
        """
        seconds, microseconds = await self.redis.time()
        now = float(seconds) + microseconds / 1_000_000
        key = _key(self.instance_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, "-inf", f"({now}")
            pipe.zadd(key, {self.boot_id: now + self.ttl_seconds})
            pipe.pexpire(key, self.ttl_seconds * 1000)
            pipe.zcard(key)
            _, _, _, live = await pipe.execute()

        live_count = int(live)
        metrics.INSTANCE_SAME_ID_COUNT.set(live_count)
        if live_count > 1:
            metrics.INSTANCE_DUPLICATE_ID.inc()
            if not self._warned:
                self._warned = True
                logger.warning(
                    "STONE_INSTANCE_ID %r is shared by %d live processes; "
                    "lease fencing cannot distinguish them",
                    self.instance_id,
                    live_count,
                )
        else:
            self._warned = False
        return live_count
