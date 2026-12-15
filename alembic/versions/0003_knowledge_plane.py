"""Knowledge plane: instruments, versions, provisions, definitions, cross-references, sync jobs.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-15

Public regulatory data only (`visibility='public'`, `tenant_id NULL`, INV-13). Content and
extraction tables are append-only: a trigger rejects UPDATE, DELETE and TRUNCATE (INV-14).
Version metadata and ingestion state are histories; the newest row is current. Only
`corpus_sync_jobs` is updated in place (job status). At most one sync job runs at a time.

Deviation from DATA_MODEL: the unique key is the row ID, derived from (manifest key, sha256,
pipeline version), not (instrument_id, sha256), so a new extraction pipeline can re-extract the
same file into new rows instead of overwriting old ones (ADR-014).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

APPEND_ONLY = (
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


def _public() -> list[sa.SchemaItem]:
    return [
        sa.Column("visibility", sa.String(16), nullable=False, server_default="public"),
        sa.Column("tenant_id", sa.Text, nullable=True),
        sa.CheckConstraint("visibility = 'public' AND tenant_id IS NULL", name="public_only"),
    ]


def upgrade() -> None:
    op.create_table(
        "instruments",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("issuer", sa.Text, nullable=False),
        sa.Column("instrument_type", sa.String(32), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("reference_no", sa.Text),
        sa.Column("jurisdiction", sa.String(8), nullable=False),
        sa.Column("topic_tags", JSONB, nullable=False),
        *_public(),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "instrument_versions",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("instrument_id", sa.Text, sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("manifest_key", sa.Text, nullable=False),
        sa.Column("sha256", sa.String(64)),
        sa.Column("storage_key", sa.String(64)),
        sa.Column("media_type", sa.Text),
        sa.Column("parser_name", sa.Text),
        sa.Column("parser_version", sa.Text),
        sa.Column("canonical_text", sa.Text, nullable=False),
        sa.Column("page_starts", JSONB, nullable=False),
        sa.Column("pages", JSONB, nullable=False),
        *_public(),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_instrument_versions_key", "instrument_versions", ["manifest_key", "created_at"]
    )
    op.create_index("ix_instrument_versions_instrument", "instrument_versions", ["instrument_id"])
    op.create_table(
        "version_metadata",
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("version_id", sa.Text, sa.ForeignKey("instrument_versions.id"), nullable=False),
        sa.Column("metadata_json", JSONB, nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_version_metadata_version", "version_metadata", ["version_id", "seq"])
    op.create_table(
        "ingestion_events",
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("version_id", sa.Text, sa.ForeignKey("instrument_versions.id"), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("detail", sa.Text),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ingestion_events_version", "ingestion_events", ["version_id", "seq"])
    op.create_table(
        "provisions",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("version_id", sa.Text, sa.ForeignKey("instrument_versions.id"), nullable=False),
        sa.Column("parent_id", sa.Text, sa.ForeignKey("provisions.id")),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("path", sa.Text, nullable=False),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("heading", sa.Text),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("page_start", sa.Integer, nullable=False),
        sa.Column("page_end", sa.Integer, nullable=False),
        sa.Column("char_start", sa.Integer, nullable=False),
        sa.Column("char_end", sa.Integer, nullable=False),
        sa.Column("subtree_char_end", sa.Integer, nullable=False),
        sa.Column("depth", sa.Integer, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
    )
    op.create_index("ix_provisions_version", "provisions", ["version_id", "char_start"])
    op.create_table(
        "definitions",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("version_id", sa.Text, sa.ForeignKey("instrument_versions.id"), nullable=False),
        sa.Column("term", sa.Text, nullable=False),
        sa.Column("provision_id", sa.Text, sa.ForeignKey("provisions.id"), nullable=False),
        sa.Column("scope_provision_id", sa.Text, sa.ForeignKey("provisions.id")),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("char_start", sa.Integer, nullable=False),
        sa.Column("char_end", sa.Integer, nullable=False),
    )
    op.create_index("ix_definitions_version", "definitions", ["version_id"])
    op.create_table(
        "cross_references",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("version_id", sa.Text, sa.ForeignKey("instrument_versions.id"), nullable=False),
        sa.Column("from_provision_id", sa.Text, sa.ForeignKey("provisions.id"), nullable=False),
        sa.Column("raw_text", sa.Text, nullable=False),
        sa.Column("char_start", sa.Integer, nullable=False),
        sa.Column("char_end", sa.Integer, nullable=False),
        sa.Column("target_instrument_id", sa.Text),
        sa.Column("external_instrument_ref", sa.Text),
        sa.Column("target_version_hint", sa.Text),
        sa.Column("target_ref", sa.Text, nullable=False),
        sa.Column("to_provision_id", sa.Text),
    )
    op.create_index("ix_cross_references_from", "cross_references", ["from_provision_id"])
    op.create_table(
        "flagged_spans",
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("version_id", sa.Text, sa.ForeignKey("instrument_versions.id"), nullable=False),
        sa.Column("char_start", sa.Integer, nullable=False),
        sa.Column("char_end", sa.Integer, nullable=False),
        sa.Column("page", sa.Integer, nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
    )
    op.create_index("ix_flagged_spans_version", "flagged_spans", ["version_id"])
    op.create_table(
        "segmentation_anomalies",
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("version_id", sa.Text, sa.ForeignKey("instrument_versions.id"), nullable=False),
        sa.Column("char_start", sa.Integer, nullable=False),
        sa.Column("page", sa.Integer, nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("detail", sa.Text, nullable=False),
    )
    op.create_index("ix_segmentation_anomalies_version", "segmentation_anomalies", ["version_id"])
    op.create_table(
        "corpus_sync_jobs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("requested_by", sa.Text, nullable=False),
        sa.Column("idempotency_key", sa.Text, unique=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("report", JSONB),
        sa.Column("error", sa.Text),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_corpus_sync_jobs_one_running ON corpus_sync_jobs ((true)) "
        "WHERE status = 'running';"
    )
    op.execute(
        """
        CREATE FUNCTION knowledge_plane_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only (INV-14)', TG_TABLE_NAME;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_no_update_delete BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION knowledge_plane_append_only();"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION knowledge_plane_append_only();"
        )


def downgrade() -> None:
    for table in APPEND_ONLY:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table};")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_update_delete ON {table};")
    op.execute("DROP FUNCTION IF EXISTS knowledge_plane_append_only();")
    op.drop_table("corpus_sync_jobs")
    for table in reversed(APPEND_ONLY):
        op.drop_table(table)
