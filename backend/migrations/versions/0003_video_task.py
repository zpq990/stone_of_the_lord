"""video task

Revision ID: b1a2c3d4e5f6
Revises: 8f3c2a1b9d4e
Create Date: 2026-12-03 10:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b1a2c3d4e5f6"
down_revision: str | None = "8f3c2a1b9d4e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "video_task",
        sa.Column("agent_task_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("brief", sa.Text(), nullable=False),
        sa.Column(
            "input_material_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("audio_material_id", sa.Uuid(), nullable=True),
        sa.Column("script", sa.Text(), nullable=True),
        sa.Column("output_storage_key", sa.String(length=512), nullable=True),
        sa.Column("output_material_id", sa.Uuid(), nullable=True),
        sa.Column("progress", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("progress >= 0 AND progress <= 100", name=op.f("ck_video_task_progress")),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name=op.f("ck_video_task_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_video_task_user_id_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_task")),
        sa.UniqueConstraint("agent_task_id", name="uq_video_task_agent_task_id"),
    )
    op.create_index(
        "ix_video_task_user_created",
        "video_task",
        ["user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_video_task_user_created", table_name="video_task")
    op.drop_table("video_task")
