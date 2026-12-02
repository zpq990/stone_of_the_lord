"""Unit of work: one session per operation, callbacks fire after commit."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

AfterCommitCallback = Callable[[], Awaitable[None]]


class UnitOfWork:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._callbacks: list[AfterCommitCallback] = []
        self._committed = False

    async def __aenter__(self) -> UnitOfWork:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        try:
            if exc_type is not None:
                await self.session.rollback()
        finally:
            await self.session.close()

    def on_commit(self, callback: AfterCommitCallback) -> None:
        self._callbacks.append(callback)

    async def commit(self) -> None:
        await self.session.commit()
        self._committed = True
        callbacks, self._callbacks = self._callbacks, []
        for callback in callbacks:
            try:
                await callback()
            except Exception:  # pragma: no cover - defensive
                # Business data is already committed; event delivery is best-effort.
                logger.warning("after-commit callback failed", exc_info=True)

    @property
    def committed(self) -> bool:
        return self._committed


UowFactory = Callable[[], UnitOfWork]


def uow_factory_from_session_factory(
    session_factory: async_sessionmaker[AsyncSession],
) -> UowFactory:
    def factory() -> UnitOfWork:
        return UnitOfWork(session_factory())

    return factory
