"""video task generated data cards

Revision ID: b7c8d9e0f1a2
Revises: a6b7c8d9e0f1
Create Date: 2026-12-07 10:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7c8d9e0f1a2"
down_revision: str | None = "a6b7c8d9e0f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "video_task",
        sa.Column(
            "image_source",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'library'"),
        ),
    )
    op.create_check_constraint(
        "image_source",
        "video_task",
        "image_source IN ('library', 'generate')",
    )
    op.add_column(
        "video_task",
        sa.Column("card_plan", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("video_task", "card_plan")
    op.drop_constraint("image_source", "video_task", type_="check")
    op.drop_column("video_task", "image_source")
