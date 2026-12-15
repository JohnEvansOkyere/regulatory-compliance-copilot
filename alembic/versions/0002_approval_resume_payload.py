"""Store the full approval decision so a crash between deciding and resuming can't lose it.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-15

The runner replays `resume_payload` into the paused graph at startup if the decision was
recorded but never applied (M1 close-out security review).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("approvals", sa.Column("resume_payload", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("approvals", "resume_payload")
