"""Table definitions mirroring the Alembic migrations, for queries.

`0001`/`0002`: agent runs, steps, approvals, audit events (tenant plane: `tenant_id NOT NULL`).
`0003`: the knowledge plane (public regulatory corpus: `visibility='public'`, `tenant_id NULL`,
INV-13). `0004`: the retrieval index (units, vectors, traces).
`0005`: conversations and turns (tenant plane).
Alembic migrations are the source of truth for the schema.
"""

from __future__ import annotations

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID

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


# ───────────────────────────── conversations (0005) ─────────────────────────────

conversations = Table(
    "conversations",
    metadata,
    Column("id", Text, primary_key=True),
    Column("tenant_id", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("id", "tenant_id", name="uq_conversations_id_tenant"),
    Index("ix_conversations_owner", "tenant_id", "created_by"),
)

conversation_turns = Table(
    "conversation_turns",
    metadata,
    Column("id", Text, primary_key=True),
    Column("conversation_id", Text, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("question", Text, nullable=False),
    Column("request_hash", String(64), nullable=False),
    Column("as_of", Date, nullable=False),
    Column("idempotency_key", Text, nullable=False),
    Column("run_id", UUID(as_uuid=False), ForeignKey("agent_runs.id")),
    Column("answer_json", JSONB(none_as_null=True)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    ForeignKeyConstraint(
        ["conversation_id", "tenant_id"],
        ["conversations.id", "conversations.tenant_id"],
        name="fk_conversation_turns_conversation",
    ),
    UniqueConstraint("conversation_id", "seq", name="uq_conversation_turns_seq"),
    UniqueConstraint(
        "conversation_id", "idempotency_key", name="uq_conversation_turns_idempotency"
    ),
    Index("ix_conversation_turns_tenant", "tenant_id", "conversation_id"),
)


# ───────────────────────────── knowledge plane (0003) ─────────────────────────────


def _public() -> list[Column[str]]:
    return [
        Column("visibility", String(16), nullable=False, server_default="public"),
        Column("tenant_id", Text, nullable=True),
    ]


instruments = Table(
    "instruments",
    metadata,
    Column("id", Text, primary_key=True),
    Column("issuer", Text, nullable=False),
    Column("instrument_type", String(32), nullable=False),
    Column("title", Text, nullable=False),
    Column("reference_no", Text),
    Column("jurisdiction", String(8), nullable=False),
    Column("topic_tags", JSONB, nullable=False),
    *_public(),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

instrument_versions = Table(
    "instrument_versions",
    metadata,
    Column("id", Text, primary_key=True),
    Column("instrument_id", Text, ForeignKey("instruments.id"), nullable=False),
    Column("manifest_key", Text, nullable=False),
    Column("sha256", String(64)),
    Column("storage_key", String(64)),
    Column("media_type", Text),
    Column("parser_name", Text),
    Column("parser_version", Text),
    Column("canonical_text", Text, nullable=False),
    Column("page_starts", JSONB, nullable=False),
    Column("pages", JSONB, nullable=False),
    *_public(),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_instrument_versions_key", "manifest_key", "created_at"),
    Index("ix_instrument_versions_instrument", "instrument_id"),
)

version_metadata = Table(
    "version_metadata",
    metadata,
    Column("seq", BigInteger, Identity(always=True), primary_key=True),
    Column("version_id", Text, ForeignKey("instrument_versions.id"), nullable=False),
    Column("metadata_json", JSONB, nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Index("ix_version_metadata_version", "version_id", "seq"),
)

ingestion_events = Table(
    "ingestion_events",
    metadata,
    Column("seq", BigInteger, Identity(always=True), primary_key=True),
    Column("version_id", Text, ForeignKey("instrument_versions.id"), nullable=False),
    Column("state", String(32), nullable=False),
    Column("detail", Text),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Index("ix_ingestion_events_version", "version_id", "seq"),
)

provisions = Table(
    "provisions",
    metadata,
    Column("id", Text, primary_key=True),
    Column("version_id", Text, ForeignKey("instrument_versions.id"), nullable=False),
    Column("parent_id", Text, ForeignKey("provisions.id")),
    Column("kind", String(32), nullable=False),
    Column("path", Text, nullable=False),
    Column("label", Text, nullable=False),
    Column("heading", Text),
    Column("text", Text, nullable=False),
    Column("page_start", Integer, nullable=False),
    Column("page_end", Integer, nullable=False),
    Column("char_start", Integer, nullable=False),
    Column("char_end", Integer, nullable=False),
    Column("subtree_char_end", Integer, nullable=False),
    Column("depth", Integer, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Index("ix_provisions_version", "version_id", "char_start"),
)

definitions = Table(
    "definitions",
    metadata,
    Column("id", Text, primary_key=True),
    Column("version_id", Text, ForeignKey("instrument_versions.id"), nullable=False),
    Column("term", Text, nullable=False),
    Column("provision_id", Text, ForeignKey("provisions.id"), nullable=False),
    Column("scope_provision_id", Text, ForeignKey("provisions.id")),
    Column("text", Text, nullable=False),
    Column("char_start", Integer, nullable=False),
    Column("char_end", Integer, nullable=False),
    Index("ix_definitions_version", "version_id"),
)

cross_references = Table(
    "cross_references",
    metadata,
    Column("id", Text, primary_key=True),
    Column("version_id", Text, ForeignKey("instrument_versions.id"), nullable=False),
    Column("from_provision_id", Text, ForeignKey("provisions.id"), nullable=False),
    Column("raw_text", Text, nullable=False),
    Column("char_start", Integer, nullable=False),
    Column("char_end", Integer, nullable=False),
    Column("target_instrument_id", Text),
    Column("external_instrument_ref", Text),
    Column("target_version_hint", Text),
    Column("target_ref", Text, nullable=False),
    # No FK: the target may be in a version stored later in the same sync.
    Column("to_provision_id", Text),
    Index("ix_cross_references_from", "from_provision_id"),
)

flagged_spans = Table(
    "flagged_spans",
    metadata,
    Column("seq", BigInteger, Identity(always=True), primary_key=True),
    Column("version_id", Text, ForeignKey("instrument_versions.id"), nullable=False),
    Column("char_start", Integer, nullable=False),
    Column("char_end", Integer, nullable=False),
    Column("page", Integer, nullable=False),
    Column("reason", String(32), nullable=False),
    Index("ix_flagged_spans_version", "version_id"),
)

segmentation_anomalies = Table(
    "segmentation_anomalies",
    metadata,
    Column("seq", BigInteger, Identity(always=True), primary_key=True),
    Column("version_id", Text, ForeignKey("instrument_versions.id"), nullable=False),
    Column("char_start", Integer, nullable=False),
    Column("page", Integer, nullable=False),
    Column("reason", String(32), nullable=False),
    Column("detail", Text, nullable=False),
    Index("ix_segmentation_anomalies_version", "version_id"),
)

corpus_sync_jobs = Table(
    "corpus_sync_jobs",
    metadata,
    Column("id", Text, primary_key=True),
    Column("status", String(32), nullable=False),
    Column("requested_by", Text, nullable=False),
    Column("idempotency_key", Text, unique=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True)),
    Column("report", JSONB),
    Column("error", Text),
)

KNOWLEDGE_APPEND_ONLY = (
    "instruments",
    "instrument_versions",
    "version_metadata",
    "ingestion_events",
    "provisions",
    "definitions",
    "cross_references",
    "flagged_spans",
    "segmentation_anomalies",
)

EMBEDDING_DIM = 384  # vector(384) in 0004: bge-small-en-v1.5 and the 384-d hash mock

retrieval_units = Table(
    "retrieval_units",
    metadata,
    Column("id", Text, primary_key=True),
    Column("strategy", String(32), nullable=False),
    Column("visibility", String(16), nullable=False),
    Column("tenant_id", Text),
    Column("instrument_id", Text, nullable=False),
    Column("version_id", Text, nullable=False),
    Column("provision_id", Text, nullable=False),
    Column("provision_ids", ARRAY(Text), nullable=False),
    Column("path", Text, nullable=False),
    Column("ref_path", Text, nullable=False),
    Column("page", Integer),
    Column("char_start", Integer, nullable=False),
    Column("char_end", Integer, nullable=False),
    Column("part", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("header", Text),
    Column("content_hash", Text, nullable=False),
    Column("tsv", TSVECTOR),  # generated in the database; never written
    Column("created_at", DateTime(timezone=True), nullable=False),
)

retrieval_unit_vectors = Table(
    "retrieval_unit_vectors",
    metadata,
    Column("unit_id", Text, ForeignKey("retrieval_units.id"), primary_key=True),
    Column("model", Text, primary_key=True),
    Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

retrieval_traces = Table(
    "retrieval_traces",
    metadata,
    Column("trace_id", Text, primary_key=True),
    Column("tenant_id", Text, nullable=False),
    Column("trace", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
