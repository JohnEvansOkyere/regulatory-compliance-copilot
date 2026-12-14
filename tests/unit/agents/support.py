"""Test doubles shared by agent-runtime tests."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from uuid import UUID

from financial_docs_copilot.adapters.fixtures.json_fixtures import JsonFixtureSource
from financial_docs_copilot.ports.fixtures import Record

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_ROOT = REPO_ROOT / "tests" / "fixtures" / "m1"
AGENTS_YAML = REPO_ROOT / "config" / "agents.yaml"
RUN_ID = str(UUID(int=1))
AS_OF = date(2026, 6, 30)


class FakeMonotonic:
    """A monotonic clock that moves only when told to."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class SpyFixtureSource:
    """Wraps a fixture source and records which collections were read, for which tenant."""

    def __init__(self, inner: JsonFixtureSource) -> None:
        self._inner = inner
        self.reads: list[tuple[str, str | None]] = []

    def public(self, collection: str) -> Sequence[Record]:
        self.reads.append((collection, None))
        return self._inner.public(collection)

    def tenant(self, collection: str, tenant_id: str) -> Sequence[Record]:
        self.reads.append((collection, tenant_id))
        return self._inner.tenant(collection, tenant_id)
