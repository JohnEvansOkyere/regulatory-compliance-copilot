"""Conversations and their turns (tenant plane; M4).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22

A conversation belongs to one user of one tenant. A turn holds the question, the run that
answered it and the final answer. The composite foreign key means a turn can't be filed under
another tenant's conversation (INV-13). `run_id` and `answer_json` start empty and are filled in
once by the application.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("created_by", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("id", "tenant_id", name="uq_conversations_id_tenant"),
    )
    op.create_index("ix_conversations_owner", "conversations", ["tenant_id", "created_by"])
    op.create_table(
        "conversation_turns",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("conversation_id", sa.Text, nullable=False),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("idempotency_key", sa.Text, nullable=False),
        sa.Column("run_id", UUID(as_uuid=False), sa.ForeignKey("agent_runs.id")),
        sa.Column("answer_json", JSONB(none_as_null=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id", "tenant_id"],
            ["conversations.id", "conversations.tenant_id"],
            name="fk_conversation_turns_conversation",
        ),
        sa.UniqueConstraint("conversation_id", "seq", name="uq_conversation_turns_seq"),
        sa.UniqueConstraint(
            "conversation_id", "idempotency_key", name="uq_conversation_turns_idempotency"
        ),
    )
    op.create_index(
        "ix_conversation_turns_tenant", "conversation_turns", ["tenant_id", "conversation_id"]
    )


def downgrade() -> None:
    op.drop_table("conversation_turns")
    op.drop_table("conversations")
