"""add per-job TTS voice and rate

Revision ID: f1a2b3c4d5e6
Revises: e0f1a2b3c4d5
Create Date: 2026-12-09 15:20:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e0f1a2b3c4d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("video_task", sa.Column("tts_voice", sa.String(length=64), nullable=True))
    op.add_column("video_task", sa.Column("tts_rate", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("video_task", "tts_rate")
    op.drop_column("video_task", "tts_voice")
