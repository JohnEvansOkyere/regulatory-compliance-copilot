"""Helpers for the synthetic 'Central Bank of Examplia' corpus, parsed once per test session.

Gold labels in tests/fixtures/synthetic_regulator/gold/ were written by hand before the
extractors, from the source documents only (see that folder's README).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from financial_docs_copilot.adapters.parsing.html_text import HtmlParser
from financial_docs_copilot.adapters.parsing.pdf_text import PdfTextLayerParser
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.domain.corpus import (
    CrossReference,
    InstrumentVersion,
    SyncReport,
    VersionRelation,
)
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.services.ingestion.manifest import (
    Manifest,
    derive_aliases,
    load_manifest,
    manifest_key,
    parse_manifest,
    to_metadata,
)
from financial_docs_copilot.services.ingestion.pipeline import (
    StructuredVersion,
    link_references,
    structure_document,
)
from financial_docs_copilot.services.ingestion.sync import CorpusSync, Parsers

REPO_ROOT = Path(__file__).resolve().parents[4]
SYNTHETIC = REPO_ROOT / "tests" / "fixtures" / "synthetic_regulator"
MANIFEST = SYNTHETIC / "manifest.yaml"


@dataclass(frozen=True)
class SyntheticCorpus:
    aliases: dict[str, str]
    versions: tuple[InstrumentVersion, ...]
    relations: tuple[VersionRelation, ...]
    structured: dict[str, StructuredVersion]
    references: dict[str, tuple[CrossReference, ...]]
    gold: dict[str, dict[str, Any]]

    def path_of(self, provision_id: str | None) -> str | None:
        if provision_id is None:
            return None
        for sv in self.structured.values():
            for p in sv.provisions:
                if p.id == provision_id:
                    return p.path
        raise KeyError(provision_id)

    def lookup(self, instrument_id: str, hint: str | None) -> Mapping[str, str] | None:
        """Resolve against the version whose label matches the hint, or the only version."""
        labels = {v.id: v.version_label for v in self.versions}
        found = [sv for sv in self.structured.values() if sv.instrument_id == instrument_id]
        if hint is not None:
            found = [sv for sv in found if labels[sv.version_id] == hint]
        return found[0].path_index() if len(found) == 1 else None


def load_catalog() -> tuple[Manifest, tuple[InstrumentVersion, ...], tuple[VersionRelation, ...]]:
    """The synthetic manifest as domain objects. Version IDs are manifest keys here
    (`syn-kyc@2025`); the sync service uses stored row IDs instead."""
    manifest = load_manifest(MANIFEST)
    versions: list[InstrumentVersion] = []
    relations: list[VersionRelation] = []
    for inst in manifest.instruments:
        for entry in inst.versions:
            key = manifest_key(inst.id, entry.version_label)
            meta = to_metadata(entry)
            versions.append(
                InstrumentVersion(
                    id=key,
                    instrument_id=inst.id,
                    version_label=meta.version_label,
                    status=meta.status,
                    verified=meta.verified,
                    effective_from=meta.effective_from,
                    effective_from_text=meta.effective_from_text,
                    effective_to=meta.effective_to,
                )
            )
            relations.extend(
                VersionRelation(
                    from_version_id=key,
                    to_version_id=r.target_key,
                    relation=r.relation,
                    effective_on=r.effective_on,
                    provision_scope=r.provision_scope,
                    evidence=r.evidence,
                )
                for r in meta.relations
            )
    return manifest, tuple(versions), tuple(relations)


def build_corpus() -> SyntheticCorpus:
    manifest, versions, relations = load_catalog()
    structured: dict[str, StructuredVersion] = {}
    gold: dict[str, dict[str, Any]] = {}
    for inst in manifest.instruments:
        for entry in inst.versions:
            if entry.local_path is None:
                continue
            key = manifest_key(inst.id, entry.version_label)
            path = REPO_ROOT / entry.local_path
            parser = HtmlParser() if path.suffix == ".html" else PdfTextLayerParser()
            structured[key] = structure_document(
                parser.parse(path.read_bytes()), version_id=key, instrument_id=inst.id
            )
            stem = path.stem
            gold[key] = json.loads((SYNTHETIC / "gold" / f"{stem}.json").read_text("utf-8"))
    aliases, _conflicts = derive_aliases(manifest)
    corpus = SyntheticCorpus(aliases, versions, relations, structured, {}, gold)
    for key, sv in structured.items():
        corpus.references[key] = link_references(sv, aliases, corpus.lookup)
    return corpus


VERSION_IDS = (
    "syn-act@2024",
    "syn-aml@2024",
    "syn-aml@2026",
    "syn-kyc@2024",
    "syn-kyc@2025",
    "syn-notice-01@2025",
    "syn-guideline-onboarding@2026-draft",
)


def d(text: str) -> date:
    return date.fromisoformat(text)


FIXED_NOW = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)


class TickingClock:
    """Moves one second per reading, so rows written in order get ordered timestamps."""

    def __init__(self, start: datetime = FIXED_NOW) -> None:
        self._now = start

    def now(self) -> datetime:
        self._now += timedelta(seconds=1)
        return self._now


# One clock for every sync in the test session, so a later sync always writes later rows.
CLOCK = TickingClock()


def make_sync(store: CorpusStore, blobs: Path, base_dir: Path = REPO_ROOT) -> CorpusSync:
    return CorpusSync(
        store,
        LocalBlobStorage(blobs),
        Parsers(pdf=PdfTextLayerParser(), html=HtmlParser()),
        CLOCK,
        base_dir,
    )


async def sync_synthetic(
    store: CorpusStore, blobs: Path, manifest_text: str | None = None, base_dir: Path = REPO_ROOT
) -> SyncReport:
    text = manifest_text if manifest_text is not None else MANIFEST.read_text("utf-8")
    sync = make_sync(store, blobs, base_dir)
    return await sync.run(parse_manifest(text), hashlib.sha256(text.encode()).hexdigest())
