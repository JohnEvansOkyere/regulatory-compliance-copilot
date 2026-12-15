"""Retrieval index: units (full-text search), unit vectors (pgvector HNSW), retrieval traces.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-15

`retrieval_units` holds both the public corpus (`visibility='public'`, `tenant_id NULL`) and,
from M6, tenant policy units (`visibility='tenant'`, `tenant_id` set); a check constraint keeps
the two consistent and every query filters on them (INV-13). Units are derived data, written
once per (unit ID) and never updated. `tsv` is generated from header + text with the 'english'
configuration. Vectors are `vector(384)` (bge-small-en-v1.5 and the 384-d hash mock), one row
per (unit, model). Retrieval traces are append-only (INV-12, INV-14) and hold IDs, counts and
timings, never query text (INV-15).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

EMBEDDING_DIM = 384
APPEND_ONLY = ("retrieval_units", "retrieval_unit_vectors", "retrieval_traces")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.create_table(
        "retrieval_units",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("strategy", sa.String(32), nullable=False),
        sa.Column("visibility", sa.String(16), nullable=False),
        sa.Column("tenant_id", sa.Text, nullable=True),
        sa.Column("instrument_id", sa.Text, nullable=False),
        sa.Column("version_id", sa.Text, nullable=False),
        sa.Column("provision_id", sa.Text, nullable=False),
        sa.Column("provision_ids", ARRAY(sa.Text), nullable=False),
        sa.Column("path", sa.Text, nullable=False),
        sa.Column("ref_path", sa.Text, nullable=False),
        sa.Column("page", sa.Integer),
        sa.Column("char_start", sa.Integer, nullable=False),
        sa.Column("char_end", sa.Integer, nullable=False),
        sa.Column("part", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("header", sa.Text),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column(
            "tsv",
            sa.dialects.postgresql.TSVECTOR,
            sa.Computed(
                "to_tsvector('english'::regconfig, coalesce(header, '') || ' ' || text)",
                persisted=True,
            ),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(visibility = 'public' AND tenant_id IS NULL)"
            " OR (visibility = 'tenant' AND tenant_id IS NOT NULL)",
            name="unit_visibility",
        ),
    )
    op.create_index("ix_retrieval_units_scope", "retrieval_units", ["strategy", "version_id"])
    op.create_index("ix_retrieval_units_tenant", "retrieval_units", ["tenant_id"])
    op.create_index("ix_retrieval_units_tsv", "retrieval_units", ["tsv"], postgresql_using="gin")
    op.create_table(
        "retrieval_unit_vectors",
        sa.Column("unit_id", sa.Text, sa.ForeignKey("retrieval_units.id"), primary_key=True),
        sa.Column("model", sa.Text, primary_key=True),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute(
        "CREATE INDEX ix_retrieval_unit_vectors_hnsw ON retrieval_unit_vectors "
        "USING hnsw (embedding vector_cosine_ops);"
    )
    op.create_table(
        "retrieval_traces",
        sa.Column("trace_id", sa.Text, primary_key=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("trace", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_retrieval_traces_tenant", "retrieval_traces", ["tenant_id"])
    # Same guard as the knowledge plane (0003): no UPDATE, DELETE or TRUNCATE.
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
    op.drop_table("retrieval_traces")
    op.drop_table("retrieval_unit_vectors")
    op.drop_table("retrieval_units")
