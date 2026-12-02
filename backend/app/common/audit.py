"""Audit log helper shared by auth and data layers."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog


def write_audit(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    action: str,
    actor_type: str = "user",
    target_type: str | None = None,
    target_id: UUID | None = None,
    trace_id: str | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            actor_type=actor_type,
            action=action,
            target_type=target_type,
            target_id=target_id,
            trace_id=trace_id,
            ip=ip,
            user_agent=user_agent,
            meta=meta or {},
        )
    )
