"""The readiness check must ask for the schema this code was written for (ADR-024)."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from financial_docs_copilot.adapters.persistence.run_store import REQUIRED_SCHEMA

ROOT = Path(__file__).resolve().parents[3]


def test_required_schema_is_the_newest_migration() -> None:
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert script.get_current_head() == REQUIRED_SCHEMA
    revisions = [r.revision for r in script.walk_revisions("base", "heads")]
    assert revisions == sorted(revisions, reverse=True)  # text order is version order
