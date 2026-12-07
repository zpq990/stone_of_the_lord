"""In-process event bus for M0.

Delivery is best-effort: handlers run as background tasks and failures are logged.
Events are only published after the business transaction commits (see UnitOfWork).
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable
from uuid import UUID

from app.messaging.bus import EventHandler
from app.messaging.events import Event

logger = logging.getLogger(__name__)


class InProcessEventBus:
    def __init__(self, dedupe_size: int = 2048) -> None:
        self._handlers: dict[str, list[EventHandler]] = {}
        self._seen: OrderedDict[UUID, None] = OrderedDict()
        self._dedupe_size = dedupe_size
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = asyncio.Lock()

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        self._handlers.setdefault(event_type, []).append(handler)

    async def start(self) -> None:
        """In-process bus needs no connection."""

    def ready(self) -> bool:
        return True

    async def publish(self, event: Event) -> None:
        async with self._lock:
            if event.event_id in self._seen:
                return
            self._seen[event.event_id] = None
            while len(self._seen) > self._dedupe_size:
                self._seen.popitem(last=False)

        handlers = list(self._handlers.get(event.event_type, ()))
        handlers.extend(self._handlers.get("*", ()))
        for handler in handlers:
            task = asyncio.create_task(self._run(handler, event))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _run(self, handler: EventHandler, event: Event) -> None:
        try:
            await handler(event)
        except Exception:  # pragma: no cover - defensive
            logger.warning(
                "event handler failed",
                extra={"event_id": str(event.event_id), "event_type": event.event_type},
                exc_info=True,
            )

    async def dispatch_now(self, event: Event) -> None:
        """Synchronous dispatch for tests."""
        handlers = list(self._handlers.get(event.event_type, ()))
        handlers.extend(self._handlers.get("*", ()))
        results: list[Awaitable[None]] = [handler(event) for handler in handlers]
        for result in results:
            await result

    async def drain(self) -> None:
        """Wait for currently queued background handler tasks to finish."""
        while self._tasks:
            tasks = list(self._tasks)
            await asyncio.gather(*tasks, return_exceptions=True)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
