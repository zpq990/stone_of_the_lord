"""Event bus protocol (in-process in M0, NATS later)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol

from app.messaging.events import Event

EventHandler = Callable[[Event], Awaitable[None]]


class EventBus(Protocol):
    async def start(self) -> None: ...

    async def publish(self, event: Event) -> None: ...

    def subscribe(self, event_type: str, handler: EventHandler) -> None: ...

    def ready(self) -> bool: ...

    async def drain(self) -> None: ...

    async def close(self) -> None: ...
