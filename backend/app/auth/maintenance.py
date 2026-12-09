"""Retention cleanup for persisted refresh tokens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_

from app.auth.models import RefreshToken
from app.db.uow import UowFactory

DEFAULT_RETENTION_DAYS = 7


async def purge_expired_refresh_tokens(
    uow_factory: UowFactory,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    now: datetime | None = None,
) -> int:
    """Delete tokens expired or revoked longer ago than the retention window.

    Runs inside the periodic maintenance cycle, so a small amount of history is
    kept for audit/debugging while the table stays bounded.
    """
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    async with uow_factory() as uow:
        result = await uow.session.execute(
            delete(RefreshToken).where(
                or_(
                    RefreshToken.expires_at < cutoff,
                    RefreshToken.revoked_at < cutoff,
                )
            )
        )
        await uow.commit()
        return int(getattr(result, "rowcount", 0) or 0)
