"""video task storyboard and subtitle timing

Revision ID: f5e6a7b8c9d0
Revises: e4d5f6a7b8c9
Create Date: 2026-12-04 18:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f5e6a7b8c9d0"
down_revision: str | None = "e4d5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "video_task",
        sa.Column(
            "storyboard",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "video_task",
        sa.Column("subtitle_timing", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "video_task",
        sa.Column("storyboard_plan", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("video_task", "storyboard_plan")
    op.drop_column("video_task", "subtitle_timing")
    op.drop_column("video_task", "storyboard")
