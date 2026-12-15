"""Helpers for the synthetic 'Central Bank of Examplia' corpus, parsed once per test session.

Gold labels in tests/fixtures/synthetic_regulator/gold/ were written by hand before the
extractors, from the source documents only (see that folder's README).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from financial_docs_copilot.adapters.parsing.html_text import HtmlParser
from financial_docs_copilot.adapters.parsing.pdf_text import PdfTextLayerParser
from financial_docs_copilot.domain.corpus import (
    CrossReference,
    InstrumentVersion,
    VersionRelation,
)
from financial_docs_copilot.services.ingestion.pipeline import (
    StructuredVersion,
    link_references,
    structure_document,
)

SYNTHETIC = Path(__file__).resolve().parents[3] / "fixtures" / "synthetic_regulator"


@dataclass(frozen=True)
class SyntheticCorpus:
    catalog: dict[str, Any]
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


def load_catalog() -> tuple[
    dict[str, Any], tuple[InstrumentVersion, ...], tuple[VersionRelation, ...]
]:
    catalog = json.loads((SYNTHETIC / "catalog.json").read_text(encoding="utf-8"))
    versions = tuple(InstrumentVersion.model_validate(v) for v in catalog["versions"])
    relations = tuple(VersionRelation.model_validate(r) for r in catalog["relations"])
    return catalog, versions, relations


def build_corpus() -> SyntheticCorpus:
    catalog, versions, relations = load_catalog()
    instrument_of = {v.id: v.instrument_id for v in versions}
    structured: dict[str, StructuredVersion] = {}
    for version_id, rel_path in catalog["files"].items():
        parser = HtmlParser() if rel_path.endswith(".html") else PdfTextLayerParser()
        document = parser.parse((SYNTHETIC / rel_path).read_bytes())
        structured[version_id] = structure_document(
            document, version_id=version_id, instrument_id=instrument_of[version_id]
        )
    gold = {
        vid: json.loads((SYNTHETIC / p).read_text(encoding="utf-8"))
        for vid, p in catalog["gold"].items()
    }
    corpus = SyntheticCorpus(catalog, versions, relations, structured, {}, gold)
    for vid, sv in structured.items():
        corpus.references[vid] = link_references(sv, catalog["aliases"], corpus.lookup)
    return corpus


VERSION_IDS = (
    "syn-act@2024",
    "syn-kyc@2024",
    "syn-kyc@2025",
    "syn-notice-01@2025",
    "syn-guideline-onboarding@2026-draft",
)


def d(text: str) -> date:
    return date.fromisoformat(text)
