"""orchestration run and step tables

Revision ID: c2b3d4e5f6a7
Revises: b1a2c3d4e5f6
Create Date: 2026-12-03 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c2b3d4e5f6a7"
down_revision: str | None = "b1a2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RUN_STATUSES = "'queued', 'running', 'completed', 'failed'"
_STEP_STATUSES = "'queued', 'running', 'completed', 'failed'"


def upgrade() -> None:
    op.create_table(
        "orchestration_run",
        sa.Column("agent_task_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), server_default=sa.text("'data_video'"), nullable=False),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("brief", sa.Text(), nullable=False),
        sa.Column(
            "input",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "source_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("video_task_id", sa.Uuid(), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
        sa.CheckConstraint("kind IN ('data_video')", name=op.f("ck_orchestration_run_kind")),
        sa.CheckConstraint(
            "progress >= 0 AND progress <= 100", name=op.f("ck_orchestration_run_progress")
        ),
        sa.CheckConstraint(
            f"status IN ({_RUN_STATUSES})", name=op.f("ck_orchestration_run_status")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_orchestration_run_user_id_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orchestration_run")),
        sa.UniqueConstraint("agent_task_id", name="uq_orchestration_run_agent_task_id"),
    )
    op.create_index(
        "ix_orchestration_run_user_created",
        "orchestration_run",
        ["user_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "orchestration_step",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("progress", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "output",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("name IN ('collect', 'video')", name=op.f("ck_orchestration_step_name")),
        sa.CheckConstraint(
            "progress >= 0 AND progress <= 100", name=op.f("ck_orchestration_step_progress")
        ),
        sa.CheckConstraint(
            f"status IN ({_STEP_STATUSES})", name=op.f("ck_orchestration_step_status")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_orchestration_step_user_id_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orchestration_step")),
        sa.UniqueConstraint("run_id", "seq", name="uq_orchestration_step_run_seq"),
    )
    op.create_index(
        "ix_orchestration_step_run",
        "orchestration_step",
        ["run_id"],
        unique=False,
    )

    op.drop_constraint(op.f("ck_agent_task_type"), "agent_task", type_="check")
    op.create_check_constraint(
        op.f("ck_agent_task_type"),
        "agent_task",
        "type IN ('sales', 'research', 'copywriting', 'video', 'orchestration', 'general')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_agent_task_type"), "agent_task", type_="check")
    op.create_check_constraint(
        op.f("ck_agent_task_type"),
        "agent_task",
        "type IN ('sales', 'research', 'copywriting', 'video', 'general')",
    )

    op.drop_index("ix_orchestration_step_run", table_name="orchestration_step")
    op.drop_table("orchestration_step")
    op.drop_index("ix_orchestration_run_user_created", table_name="orchestration_run")
    op.drop_table("orchestration_run")
