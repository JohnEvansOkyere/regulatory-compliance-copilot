"""Corpus sync: manifest → stored, structured versions. Idempotent (M2-AT5).

For each manifest version:

* No file pinned yet → registered without content, so it still takes part in
  `resolve_in_force` (e.g. a superseded version we haven't obtained).
* File pinned → bytes come from blob storage (put there by `scripts/fetch_corpus.py`) or the
  entry's `local_path`, and must hash to the pinned value, or nothing is stored.
* The stored row's ID is derived from (manifest key, sha256, pipeline version), plus the OCR
  engine when OCR supplied any page (ADR-015). Same bytes and same pipeline → same row →
  nothing re-parsed; only a changed manifest entry is appended as new metadata. Different
  bytes, a new extraction pipeline, or a version first read without OCR and now readable with
  it → a new row. Old rows are never edited or deleted (INV-14); the newest row per manifest
  key is current.

Unverified entries are stored like any other but `resolve_in_force` never treats them as in
force (ADR-007). Cross-references are resolved against the version of the target instrument
named by the reference's year, or its only version.
"""

from __future__ import annotations

import asyncio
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
    TextSource,
    VersionMetadata,
    VersionRecord,
    current_versions,
    low_quality_pages,
    transition,
)
from financial_docs_copilot.ports.blob_storage import BlobIntegrityError, BlobNotFound, BlobStorage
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
PIPELINE_VERSION = "m2.2"

_S = IngestionState


def version_row_id(key: str, sha256: str | None, ocr: str | None = None) -> str:
    """Row ID of a version. `ocr` names the engine ('tesseract 5.5.0') only when OCR supplied
    at least one page, so re-reading a scan with OCR (or another engine) makes a new row."""
    if ocr is None:
        return stable_id("version", key, sha256 or "no-file", PIPELINE_VERSION)
    return stable_id("version", key, sha256 or "no-file", PIPELINE_VERSION, "ocr", ocr)


def _ocr_engine_of(record: VersionRecord) -> str | None:
    """The OCR identity ('tesseract 5.5.0') a stored row was read with, from its layered
    parser name/version ('pypdf+tesseract', '5.x+5.5.0'); None for a text-only reading."""
    name, version = record.parser_name or "", record.parser_version or ""
    if "+" not in name or "+" not in version:
        return None
    return f"{name.split('+', 1)[1]} {version.split('+', 1)[1]}"


@dataclass(frozen=True)
class Parsers:
    pdf: DocumentParser
    html: DocumentParser
    ocr: str | None = None  # '<engine> <version>' when the PDF parser can OCR, else None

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
    return low_quality_pages(structured.pages)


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

        # Storage may be remote (S3): keep its blocking calls off the event loop.
        data = await asyncio.to_thread(self._load_bytes, entry.sha256, entry.local_path)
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

        ocr = self._parsers.ocr
        if ocr is not None:
            read_with_ocr = await self._store.get_version(version_row_id(key, digest, ocr))
            if read_with_ocr is not None:
                return await self._metadata_only(key, read_with_ocr, metadata), None
        existing = await self._store.get_version(version_row_id(key, digest))
        if ocr is None:
            # Without OCR here, any stored reading of this same file by *this* pipeline is
            # reused; prefer the one resolved last (an OCR'd reading made on another host), so
            # it is never re-read worse and metadata lands on the row that is read.
            same_file = [
                r
                for r in await self._store.list_versions(inst.id)
                if r.manifest_key == key
                and r.sha256 == digest
                and r.id == version_row_id(key, digest, _ocr_engine_of(r))
            ]
            if same_file:
                best = max(same_file, key=lambda r: (r.metadata_seq, r.id))
                return await self._metadata_only(key, best, metadata), None
        # A row read without OCR is reused unless it has unreadable pages that OCR, now
        # available, could fill in.
        if existing is not None and (ocr is None or not existing.low_quality_pages):
            return await self._metadata_only(key, existing, metadata), None

        choice = self._parsers.for_bytes(data)
        if choice is None:
            return SyncItem(
                manifest_key=key, outcome=SyncOutcome.PARSE_FAILED, detail="unsupported file type"
            ), None
        parser, media_type = choice
        try:
            # Off the event loop: OCR of a scanned Act takes minutes.
            document = await asyncio.to_thread(parser.parse, data)
        except ParseError as exc:
            return SyncItem(
                manifest_key=key, outcome=SyncOutcome.PARSE_FAILED, detail=str(exc)
            ), None
        except Exception as exc:  # one odd document fails only its own item
            return SyncItem(
                manifest_key=key,
                outcome=SyncOutcome.PARSE_FAILED,
                detail=f"parser error ({type(exc).__name__})",  # type only: no document text
            ), None
        used_ocr = any(p.source is TextSource.OCR for p in document.pages)
        row_id = version_row_id(key, digest, ocr if used_ocr else None)
        if existing is not None and existing.id == row_id:
            # OCR was tried but supplied no page: nothing new to store.
            return await self._metadata_only(key, existing, metadata), None
        await asyncio.to_thread(self._storage.put, data)
        try:
            structured = structure_document(document, version_id=row_id, instrument_id=inst.id)
        except Exception as exc:  # one odd document fails only its own item
            return SyncItem(
                manifest_key=key,
                outcome=SyncOutcome.PARSE_FAILED,
                detail=f"structuring error ({type(exc).__name__})",
            ), None
        pending = _Pending(key, entry, inst.id, digest, media_type, parser, structured, row_id)
        return SyncItem(manifest_key=key, outcome=SyncOutcome.CREATED), pending

    def _load_bytes(self, sha256: str, local_path: str | None) -> bytes | None:
        try:
            return self._storage.get(sha256)
        except (BlobNotFound, BlobIntegrityError):
            # A corrupt stored copy fails only this item: fall back to the local file, and
            # otherwise report it missing (M2 security review S3).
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
        """Record the manifest entry on the stored row it resolved to, and make that row the
        current one for its key. Metadata always goes to the row that will be read (M2 review
        B1): if the row isn't current (an earlier file re-pinned, or a host without OCR), its
        metadata is re-recorded so it becomes current again."""
        current = current_versions(
            [
                r
                for r in await self._store.list_versions(existing.instrument_id)
                if r.manifest_key == key
            ]
        )
        is_current = bool(current) and current[0].id == existing.id
        unchanged = existing.metadata.fingerprint() == metadata.fingerprint()
        if is_current and unchanged:
            outcome = SyncOutcome.UNCHANGED
        else:
            await self._store.append_metadata(existing.id, metadata, self._clock.now())
            outcome = SyncOutcome.METADATA_UPDATED if is_current else SyncOutcome.REACTIVATED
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
