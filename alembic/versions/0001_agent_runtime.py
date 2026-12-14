"""Agent runtime: runs, steps, approvals, append-only audit events (M1).

Revision ID: 0001
Revises:
Create Date: 2026-12-14

A merged migration is never edited (DATA_MODEL integrity rules). LangGraph's checkpoint tables
are created by the Postgres saver's own `setup()`, not here.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("task_type", sa.String(32), nullable=False),
        sa.Column("principal_id", sa.Text, nullable=False),
        sa.Column("principal_role", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("graph_version", sa.String(32), nullable=False),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("request_json", JSONB, nullable=False),
        sa.Column("idempotency_key", sa.Text),
        sa.Column("request_hash", sa.String(64)),
        sa.Column("budget_json", JSONB, nullable=False),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.Column("ended_at", TS),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_agent_runs_tenant_idempotency"
        ),
        sa.CheckConstraint(
            "status IN ('running','awaiting_human','completed','abstained','escalated','failed')",
            name="ck_agent_runs_status",
        ),
    )
    op.create_index("ix_agent_runs_tenant_status", "agent_runs", ["tenant_id", "status"])

    op.create_table(
        "agent_steps",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("run_id", UUID(as_uuid=False), sa.ForeignKey("agent_runs.id"), nullable=False),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("node", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("tool_name", sa.String(64)),
        sa.Column("input_redacted", JSONB),
        sa.Column("output_redacted", JSONB),
        sa.Column("model", sa.Text),
        sa.Column("prompt_version", sa.Text),
        sa.Column("tokens_in", sa.Integer, nullable=False),
        sa.Column("tokens_out", sa.Integer, nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("item_id", sa.Text),
        sa.Column("created_at", TS, nullable=False),
        # Insertion order: the tie-breaker when timestamps are equal.
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), nullable=False),
    )
    op.create_index("ix_agent_steps_tenant_run", "agent_steps", ["tenant_id", "run_id"])

    op.create_table(
        "approvals",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("run_id", UUID(as_uuid=False), sa.ForeignKey("agent_runs.id"), nullable=False),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("interrupt", sa.String(32), nullable=False),
        sa.Column("required_role", sa.String(32), nullable=False),
        sa.Column("item_ids", JSONB, nullable=False),
        sa.Column("items_needing_review", JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("decision", sa.String(16)),
        sa.Column("decided_by", sa.Text),
        sa.Column("reason", sa.Text),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("decided_at", TS),
    )
    op.create_index("ix_approvals_tenant_status", "approvals", ["tenant_id", "status"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.Text, nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.Text, nullable=False),
        sa.Column("run_id", sa.Text),
        sa.Column("correlation_id", sa.Text),
        sa.Column("payload_redacted", JSONB, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        # Insertion order: the tie-breaker when timestamps are equal.
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), nullable=False),
    )
    op.create_index("ix_audit_events_tenant_run", "audit_events", ["tenant_id", "run_id"])

    # INV-14: audit events are append-only, enforced by the database itself.
    op.execute(
        """
        CREATE FUNCTION audit_events_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only (INV-14)';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_update_delete BEFORE UPDATE OR DELETE ON audit_events "
        "FOR EACH ROW EXECUTE FUNCTION audit_events_append_only();"
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_events_no_truncate ON audit_events;")
    op.execute("DROP TRIGGER IF EXISTS audit_events_no_update_delete ON audit_events;")
    op.execute("DROP FUNCTION IF EXISTS audit_events_append_only();")
    op.drop_table("audit_events")
    op.drop_table("approvals")
    op.drop_table("agent_steps")
    op.drop_table("agent_runs")
