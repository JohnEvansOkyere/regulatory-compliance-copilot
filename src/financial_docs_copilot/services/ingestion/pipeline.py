"""Ingestion pipeline for one instrument version: parsed pages → structured provisions.

Two steps, because cross-references between instruments can only be resolved once every
version in the batch has been structured:

1. `structure_document`: canonical text, provision tree, definitions (per version).
2. `link_references`: cross-references, resolved through a caller-supplied lookup.

IDs are UUIDv5 over (version, path, occurrence), so re-ingesting identical bytes gives identical
IDs (M2-AT5) and nothing depends on run order.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import (
    CrossReference,
    Definition,
    FlaggedSpan,
    ParsedDocument,
    ParsedPage,
    Provision,
    SegmentationAnomaly,
)
from financial_docs_copilot.services.ingestion.canonical import CanonicalText, build_canonical_text
from financial_docs_copilot.services.ingestion.crossrefs import (
    Lookup,
    extract_cross_references,
    path_index,
)
from financial_docs_copilot.services.ingestion.definitions import extract_definitions
from financial_docs_copilot.services.ingestion.segmenter import segment

# Fixed namespace for knowledge-plane IDs. Never change it: IDs would stop being stable.
CORPUS_NAMESPACE = uuid.UUID("6d2f0a4e-4b1c-5a8e-9a57-2f1b6c0e7d31")


def stable_id(kind: str, *parts: str | int) -> str:
    return str(uuid.uuid5(CORPUS_NAMESPACE, "|".join([kind, *map(str, parts)])))


@dataclass(frozen=True)
class StructuredVersion:
    version_id: str
    instrument_id: str
    parser_name: str
    parser_version: str
    pages: tuple[ParsedPage, ...]
    canonical: CanonicalText
    provisions: tuple[Provision, ...]
    definitions: tuple[Definition, ...]
    flagged: tuple[FlaggedSpan, ...]
    anomalies: tuple[SegmentationAnomaly, ...]

    def path_index(self) -> dict[str, str]:
        return path_index(self.provisions)

    def by_path(self, path: str) -> Provision | None:
        return next((p for p in self.provisions if p.path == path), None)


def structure_document(
    document: ParsedDocument, *, version_id: str, instrument_id: str
) -> StructuredVersion:
    canonical = build_canonical_text(document)
    result = segment(
        canonical, version_id, lambda path, n: stable_id("provision", version_id, path, n)
    )
    definitions = extract_definitions(
        result.provisions,
        lambda path, term, n: stable_id("definition", version_id, path, term, n),
    )
    return StructuredVersion(
        version_id=version_id,
        instrument_id=instrument_id,
        parser_name=document.parser_name,
        parser_version=document.parser_version,
        pages=document.pages,
        canonical=canonical,
        provisions=result.provisions,
        definitions=definitions,
        flagged=result.flagged,
        anomalies=result.anomalies,
    )


def link_references(
    version: StructuredVersion, aliases: Mapping[str, str], lookup: Lookup
) -> tuple[CrossReference, ...]:
    return extract_cross_references(
        version.provisions,
        version.instrument_id,
        aliases,
        lookup,
        lambda path, n: stable_id("crossref", version.version_id, path, n),
    )
