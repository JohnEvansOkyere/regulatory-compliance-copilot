"""Table definitions for Alembic `0001` (agent runs, steps, approvals, audit events).

Alembic migrations are the source of truth for the schema; these definitions mirror `0001` for
queries. Tenant-plane tables have `tenant_id NOT NULL` (INV-13).
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = MetaData()

agent_runs = Table(
    "agent_runs",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("tenant_id", Text, nullable=False),
    Column("task_type", String(32), nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("principal_role", String(32), nullable=False),
    Column("status", String(32), nullable=False),
    Column("graph_version", String(32), nullable=False),
    Column("as_of", Date, nullable=False),
    Column("request_json", JSONB, nullable=False),
    Column("idempotency_key", Text),
    Column("request_hash", String(64)),
    Column("budget_json", JSONB, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True)),
    UniqueConstraint("tenant_id", "idempotency_key", name="uq_agent_runs_tenant_idempotency"),
    Index("ix_agent_runs_tenant_status", "tenant_id", "status"),
)

agent_steps = Table(
    "agent_steps",
    metadata,
    Column("id", Text, primary_key=True),
    Column("run_id", UUID(as_uuid=False), ForeignKey("agent_runs.id"), nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("node", String(64), nullable=False),
    Column("mode", String(16), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("tool_name", String(64)),
    Column("input_redacted", JSONB),
    Column("output_redacted", JSONB),
    Column("model", Text),
    Column("prompt_version", Text),
    Column("tokens_in", Integer, nullable=False),
    Column("tokens_out", Integer, nullable=False),
    Column("latency_ms", Integer, nullable=False),
    Column("outcome", String(32), nullable=False),
    Column("item_id", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("seq", BigInteger, Identity(always=True), nullable=False),
    Index("ix_agent_steps_tenant_run", "tenant_id", "run_id"),
)

approvals = Table(
    "approvals",
    metadata,
    Column("id", Text, primary_key=True),
    Column("run_id", UUID(as_uuid=False), ForeignKey("agent_runs.id"), nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("interrupt", String(32), nullable=False),
    Column("required_role", String(32), nullable=False),
    Column("item_ids", JSONB, nullable=False),
    Column("items_needing_review", JSONB, nullable=False),
    Column("status", String(16), nullable=False),
    Column("decision", String(16)),
    Column("decided_by", Text),
    Column("reason", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("decided_at", DateTime(timezone=True)),
    Column("resume_payload", JSONB),
    Index("ix_approvals_tenant_status", "tenant_id", "status"),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", Text, primary_key=True),
    Column("tenant_id", Text, nullable=False),
    Column("actor_type", String(16), nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("event_type", String(64), nullable=False),
    Column("entity_type", String(64), nullable=False),
    Column("entity_id", Text, nullable=False),
    Column("run_id", Text),
    Column("correlation_id", Text),
    Column("payload_redacted", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("seq", BigInteger, Identity(always=True), nullable=False),
    Index("ix_audit_events_tenant_run", "tenant_id", "run_id"),
)
