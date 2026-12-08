"""Bounded shutdown helpers.

The application must be able to exit even when an upstream call or a task's
cancellation handler is stuck. These helpers never wait past their deadline and
keep a strong reference to abandoned tasks so late exceptions are observed.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Iterable
from typing import Any

from app.common import metrics

logger = logging.getLogger(__name__)

_abandoned: set[asyncio.Task[Any]] = set()


def _component(name: str) -> str:
    """Sanitize a human-readable phase name for use as a metric label."""
    return name.strip().lower().replace(" ", "_").replace("-", "_")


class ShutdownBudget:
    """A monotonic deadline shared by all shutdown phases."""

    def __init__(self, total_seconds: float) -> None:
        self._deadline = time.monotonic() + max(0.0, total_seconds)

    def remaining(self) -> float:
        return max(0.0, self._deadline - time.monotonic())


async def wait_bounded(
    name: str,
    awaitable: Awaitable[Any],
    timeout_seconds: float,
) -> bool:
    """Await ``awaitable`` for at most ``timeout_seconds``.

    Returns ``True`` when it completed, ``False`` when it was cancelled. Unlike
    ``asyncio.wait_for``, this does not wait for cancellation to finish, so a
    task that suppresses ``CancelledError`` cannot block shutdown.
    """
    task = asyncio.ensure_future(awaitable)
    component = _component(name)
    started = time.monotonic()
    timeout_seconds = max(0.0, timeout_seconds)
    try:
        if timeout_seconds > 0:
            _, pending = await asyncio.wait({task}, timeout=timeout_seconds)
            if not pending:
                _consume(task, name)
                return True
        else:
            pending = {task}

        task.cancel()
        _abandon(task, name)
        logger.warning("%s did not finish within %.1fs; cancelled", name, timeout_seconds)
        if timeout_seconds > 0:
            metrics.SHUTDOWN_PHASES_TIMED_OUT.labels(component=component).inc()
        return False
    finally:
        metrics.SHUTDOWN_DURATION.labels(component=component).observe(time.monotonic() - started)


async def cancel_tasks(
    name: str,
    tasks: Iterable[asyncio.Task[Any]],
    timeout_seconds: float | None,
) -> None:
    """Cancel ``tasks`` and wait for them, optionally bounded by ``timeout_seconds``."""
    component = _component(name)
    started = time.monotonic()
    try:
        pending: list[asyncio.Task[Any]] = []
        for task in tasks:
            if task.done():
                _consume(task, name)
            else:
                pending.append(task)
        for task in pending:
            task.cancel()
        if not pending:
            return
        if timeout_seconds is None:
            await asyncio.gather(*pending, return_exceptions=True)
            return

        done, still_pending = await asyncio.wait(set(pending), timeout=max(0.0, timeout_seconds))
        for task in done:
            _consume(task, name)
        for task in still_pending:
            _abandon(task, name)
        if still_pending:
            metrics.SHUTDOWN_ABANDONED_TASKS.labels(component=component).inc(len(still_pending))
            if timeout_seconds > 0:
                metrics.SHUTDOWN_PHASES_TIMED_OUT.labels(component=component).inc()
            logger.warning(
                "%s: %d task(s) did not stop within %.1fs",
                name,
                len(still_pending),
                timeout_seconds,
            )
    finally:
        metrics.SHUTDOWN_DURATION.labels(component=component).observe(time.monotonic() - started)


def _consume(task: asyncio.Task[Any], name: str) -> None:
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.warning("%s failed during shutdown: %s", name, error)


def _abandon(task: asyncio.Task[Any], name: str) -> None:
    _abandoned.add(task)
    task.add_done_callback(lambda done: _finish_abandoned(done, name))


def _finish_abandoned(task: asyncio.Task[Any], name: str) -> None:
    _abandoned.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.warning("%s failed after shutdown timeout: %s", name, error)
