"""task ownership leases

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-12-07 11:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8d9e0f1a2b3"
down_revision: str | None = "b7c8d9e0f1a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("agent_task", "video_task", "orchestration_run")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("owner_id", sa.String(length=128), nullable=True))
        op.add_column(
            table,
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.add_column(
            table,
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index(
            f"ix_{table}_status_lease",
            table,
            ["status", "lease_expires_at"],
        )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_index(f"ix_{table}_status_lease", table_name=table)
        op.drop_column(table, "heartbeat_at")
        op.drop_column(table, "lease_expires_at")
        op.drop_column(table, "owner_id")
