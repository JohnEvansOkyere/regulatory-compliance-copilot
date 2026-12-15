"""Corpus sync: manifest → stored, structured versions. Idempotent (M2-AT5).

For each manifest version:

* No file pinned yet → registered without content, so it still takes part in
  `resolve_in_force` (e.g. a superseded version we haven't obtained).
* File pinned → bytes come from blob storage (put there by `scripts/fetch_corpus.py`) or the
  entry's `local_path`, and must hash to the pinned value, or nothing is stored.
* The stored row's ID is derived from (manifest key, sha256, pipeline version). Same bytes and
  same pipeline → same row → nothing re-parsed; only a changed manifest entry is appended as new
  metadata. Different bytes, or a new extraction pipeline, → a new row. Old rows are never
  edited or deleted (INV-14); the newest row per manifest key is current.

Unverified entries are stored like any other but `resolve_in_force` never treats them as in
force (ADR-007). Cross-references are resolved against the version of the target instrument
named by the reference's year, or its only version.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.domain.corpus import (
    IngestionState,
    SyncItem,
    SyncOutcome,
    SyncReport,
    VersionMetadata,
    VersionRecord,
    current_versions,
    transition,
)
from financial_docs_copilot.ports.blob_storage import BlobNotFound, BlobStorage
from financial_docs_copilot.ports.corpus_store import CorpusStore, NewVersion
from financial_docs_copilot.ports.parser import DocumentParser, ParseError
from financial_docs_copilot.services.ingestion.crossrefs import Lookup, path_index
from financial_docs_copilot.services.ingestion.manifest import (
    Manifest,
    ManifestError,
    ManifestInstrument,
    ManifestVersion,
    derive_aliases,
    manifest_key,
    resolve_local_path,
    to_instrument,
    to_metadata,
)
from financial_docs_copilot.services.ingestion.pipeline import (
    StructuredVersion,
    link_references,
    stable_id,
    structure_document,
)

# Bump when parsing, segmentation or extraction changes what is stored. A new value makes the
# next sync create new extraction rows instead of reusing old ones (INV-14).
PIPELINE_VERSION = "m2.1"

# Pages below this parser-reported quality are listed for human review (ADR-008).
LOW_QUALITY = 0.5

_S = IngestionState


def version_row_id(key: str, sha256: str | None) -> str:
    return stable_id("version", key, sha256 or "no-file", PIPELINE_VERSION)


@dataclass(frozen=True)
class Parsers:
    pdf: DocumentParser
    html: DocumentParser

    def for_bytes(self, data: bytes) -> tuple[DocumentParser, str] | None:
        head = data[:1024].lstrip().lower()
        if data.startswith(b"%PDF-"):
            return self.pdf, "application/pdf"
        if head.startswith((b"<!doctype html", b"<html")):
            return self.html, "text/html"
        return None


@dataclass
class _Pending:
    key: str
    entry: ManifestVersion
    instrument_id: str
    sha256: str
    media_type: str
    parser: DocumentParser
    structured: StructuredVersion
    row_id: str


def _states(structured: StructuredVersion) -> tuple[tuple[IngestionState, str | None], ...]:
    states: list[tuple[IngestionState, str | None]] = [(_S.REGISTERED, None)]
    current = transition(_S.REGISTERED, _S.FETCHED)
    states.append((current, None))
    if not structured.provisions:
        reason = "no provisions found (no text layer or unrecognised numbering)"
        states.append((transition(current, _S.NEEDS_MANUAL_REVIEW), reason))
    else:
        states.append((transition(current, _S.PARSED), None))
    return tuple(states)


def _low_quality(structured: StructuredVersion) -> tuple[int, ...]:
    return tuple(p.number for p in structured.pages if (p.quality or 0.0) < LOW_QUALITY)


class CorpusSync:
    def __init__(
        self,
        store: CorpusStore,
        storage: BlobStorage,
        parsers: Parsers,
        clock: Clock,
        base_dir: Path,
    ) -> None:
        self._store = store
        self._storage = storage
        self._parsers = parsers
        self._clock = clock
        self._base_dir = base_dir

    async def run(self, manifest: Manifest, manifest_sha256: str) -> SyncReport:
        aliases, conflicts = derive_aliases(manifest)
        warnings = [f"ambiguous alias dropped: {c}" for c in conflicts]
        items: list[SyncItem] = []
        pending: list[_Pending] = []

        for inst in manifest.instruments:
            instrument = to_instrument(inst)
            if not await self._store.add_instrument(instrument):
                stored = await self._store.get_instrument(inst.id)
                if stored != instrument:
                    warnings.append(
                        f"{inst.id}: instrument details differ from the stored ones; "
                        "stored details kept (instrument rows are never overwritten)"
                    )
            for entry in inst.versions:
                item, new = await self._sync_version(inst, entry)
                if new is not None:
                    pending.append(new)
                else:
                    items.append(item)

        indexes, labels = await self._lookup_indexes(pending)

        def lookup(instrument_id: str, hint: str | None) -> Mapping[str, str] | None:
            found = [k for k in indexes if k.startswith(f"{instrument_id}@")]
            if hint is not None:
                found = [k for k in found if labels[k] == hint]
            return indexes[found[0]] if len(found) == 1 else None

        for p in pending:
            items.append(await self._save(p, aliases, lookup))

        items.sort(key=lambda i: i.manifest_key)
        return SyncReport(
            manifest_sha256=manifest_sha256,
            pipeline_version=PIPELINE_VERSION,
            items=tuple(items),
            warnings=tuple(warnings),
        )

    async def _sync_version(
        self, inst: ManifestInstrument, entry: ManifestVersion
    ) -> tuple[SyncItem, _Pending | None]:
        key = manifest_key(inst.id, entry.version_label)
        metadata = to_metadata(entry)
        now = self._clock.now()

        if entry.sha256 is None:
            row_id = version_row_id(key, None)
            existing = await self._store.get_version(row_id)
            if existing is None:
                await self._store.save_version(
                    NewVersion(
                        id=row_id, instrument_id=inst.id, manifest_key=key, sha256=None,
                        storage_key=None, media_type=None, parser_name=None,
                        parser_version=None, canonical_text="", page_starts=(), pages=(),
                        metadata=metadata, states=((_S.REGISTERED, "no file obtained yet"),),
                    ),
                    now,
                )  # fmt: skip
                return SyncItem(
                    manifest_key=key,
                    outcome=SyncOutcome.REGISTERED_WITHOUT_FILE,
                    version_id=row_id,
                    ingestion_state=_S.REGISTERED,
                ), None
            return await self._metadata_only(key, existing, metadata), None

        data = self._load_bytes(entry.sha256, entry.local_path)
        if data is None:
            return SyncItem(
                manifest_key=key,
                outcome=SyncOutcome.MISSING_FILE,
                detail="file not in storage and no readable local_path: run fetch_corpus",
            ), None
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry.sha256:
            return SyncItem(
                manifest_key=key,
                outcome=SyncOutcome.HASH_MISMATCH,
                detail=f"pinned {entry.sha256[:12]}…, file is {digest[:12]}…; nothing stored",
            ), None

        row_id = version_row_id(key, digest)
        existing = await self._store.get_version(row_id)
        if existing is not None:
            return await self._metadata_only(key, existing, metadata), None

        choice = self._parsers.for_bytes(data)
        if choice is None:
            return SyncItem(
                manifest_key=key, outcome=SyncOutcome.PARSE_FAILED, detail="unsupported file type"
            ), None
        parser, media_type = choice
        try:
            document = parser.parse(data)
        except ParseError as exc:
            return SyncItem(
                manifest_key=key, outcome=SyncOutcome.PARSE_FAILED, detail=str(exc)
            ), None
        self._storage.put(data)
        structured = structure_document(document, version_id=row_id, instrument_id=inst.id)
        pending = _Pending(key, entry, inst.id, digest, media_type, parser, structured, row_id)
        return SyncItem(manifest_key=key, outcome=SyncOutcome.CREATED), pending

    def _load_bytes(self, sha256: str, local_path: str | None) -> bytes | None:
        try:
            return self._storage.get(sha256)
        except BlobNotFound:
            pass
        if local_path is None:
            return None
        try:
            return resolve_local_path(self._base_dir, local_path).read_bytes()
        except (OSError, ManifestError):
            return None

    async def _metadata_only(
        self, key: str, existing: VersionRecord, metadata: VersionMetadata
    ) -> SyncItem:
        if existing.metadata.fingerprint() == metadata.fingerprint():
            outcome = SyncOutcome.UNCHANGED
        else:
            await self._store.append_metadata(existing.id, metadata, self._clock.now())
            outcome = SyncOutcome.METADATA_UPDATED
        return SyncItem(
            manifest_key=key,
            outcome=outcome,
            version_id=existing.id,
            ingestion_state=existing.ingestion_state,
            provision_count=existing.provision_count,
            flagged_count=existing.flagged_count,
            anomaly_count=existing.anomaly_count,
            unresolved_reference_count=existing.unresolved_reference_count,
            low_quality_pages=existing.low_quality_pages,
        )

    async def _lookup_indexes(
        self, pending: Sequence[_Pending]
    ) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
        """Path index and version label per manifest key: current stored rows, overridden by
        rows created in this sync."""
        indexes: dict[str, dict[str, str]] = {}
        labels: dict[str, str] = {}
        for record in current_versions(await self._store.list_versions()):
            if record.sha256 is None:
                continue
            indexes[record.manifest_key] = path_index(await self._store.provisions(record.id))
            labels[record.manifest_key] = record.metadata.version_label
        for p in pending:
            indexes[p.key] = p.structured.path_index()
            labels[p.key] = p.entry.version_label
        return indexes, labels

    async def _save(
        self,
        p: _Pending,
        aliases: Mapping[str, str],
        lookup: Lookup,
    ) -> SyncItem:
        refs = link_references(p.structured, aliases, lookup)
        states = _states(p.structured)
        sv = p.structured
        await self._store.save_version(
            NewVersion(
                id=p.row_id,
                instrument_id=p.instrument_id,
                manifest_key=p.key,
                sha256=p.sha256,
                storage_key=p.sha256,
                media_type=p.media_type,
                parser_name=sv.parser_name,
                parser_version=sv.parser_version,
                canonical_text=sv.canonical.text,
                page_starts=sv.canonical.page_starts,
                pages=tuple(page.model_copy(update={"text": ""}) for page in sv.pages),
                metadata=to_metadata(p.entry),
                states=states,
                provisions=sv.provisions,
                definitions=sv.definitions,
                cross_references=refs,
                flagged=sv.flagged,
                anomalies=sv.anomalies,
            ),
            self._clock.now(),
        )
        return SyncItem(
            manifest_key=p.key,
            outcome=SyncOutcome.CREATED,
            version_id=p.row_id,
            ingestion_state=states[-1][0],
            detail=states[-1][1],
            provision_count=len(sv.provisions),
            flagged_count=len(sv.flagged),
            anomaly_count=len(sv.anomalies),
            unresolved_reference_count=sum(1 for r in refs if not r.resolved),
            low_quality_pages=_low_quality(sv),
        )
