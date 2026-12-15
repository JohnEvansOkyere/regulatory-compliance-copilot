"""Test doubles shared by agent-runtime tests."""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import cache
from pathlib import Path
from uuid import UUID

from financial_docs_copilot.adapters.fixtures.json_fixtures import JsonFixtureSource
from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.ports.fixtures import FixtureSource, Record
from financial_docs_copilot.services.corpus_reader import KnowledgeCorpusReader
from financial_docs_copilot.services.fixture_refs import ManifestIds, ResolvingFixtureSource
from financial_docs_copilot.services.ingestion.manifest import load_manifest
from unit.services.ingestion._synthetic import MANIFEST, sync_synthetic

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_ROOT = REPO_ROOT / "tests" / "fixtures" / "m1"
AGENTS_YAML = REPO_ROOT / "config" / "agents.yaml"
RUN_ID = str(UUID(int=1))
AS_OF = date(2026, 6, 30)

# The synthetic AML Directive in the synthetic regulator corpus: version 2024 (five years'
# record retention) is superseded on 2026-01-01 by version 2026 (six years).
IDS = ManifestIds(load_manifest(MANIFEST))
AML_V1 = IDS.version("syn-aml@2024")
AML_V2 = IDS.version("syn-aml@2026")
S13 = IDS.provision("syn-aml@2026", "Part II > s.13")  # record keeping
EV_S13 = f"ev-{S13}"


@cache
def synced_corpus() -> InMemoryCorpusStore:
    """The synthetic regulator corpus, synced once per test session and then only read.
    Synced on its own thread so it can be built from inside a running event loop."""

    def build() -> InMemoryCorpusStore:
        store = InMemoryCorpusStore()
        asyncio.run(sync_synthetic(store, Path(tempfile.mkdtemp(prefix="regcomply-blobs-"))))
        return store

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(build).result()


def corpus_reader() -> KnowledgeCorpusReader:
    return KnowledgeCorpusReader(synced_corpus())


def placeholder_fixtures() -> FixtureSource:
    """The M1 placeholder data, with its corpus references resolved."""
    return ResolvingFixtureSource(JsonFixtureSource(FIXTURES_ROOT), IDS)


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

    def __init__(self, inner: FixtureSource) -> None:
        self._inner = inner
        self.reads: list[tuple[str, str | None]] = []

    def public(self, collection: str) -> Sequence[Record]:
        self.reads.append((collection, None))
        return self._inner.public(collection)

    def tenant(self, collection: str, tenant_id: str) -> Sequence[Record]:
        self.reads.append((collection, tenant_id))
        return self._inner.tenant(collection, tenant_id)
