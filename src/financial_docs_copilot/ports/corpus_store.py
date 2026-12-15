"""Knowledge-plane storage port (DATA_MODEL: Knowledge plane).

Public regulatory data only: no tenant data lives here (INV-13). Content rows are written once;
metadata and ingestion state are append-only histories whose latest entry is current (INV-14).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from financial_docs_copilot.domain.corpus import (
    CrossReference,
    Definition,
    FlaggedSpan,
    IngestionState,
    Instrument,
    ParsedPage,
    Provision,
    SegmentationAnomaly,
    SyncJob,
    SyncReport,
    SyncStatus,
    VersionMetadata,
    VersionRecord,
)


@dataclass(frozen=True)
class NewVersion:
    """Everything stored for a newly ingested file, written in one transaction."""

    id: str
    instrument_id: str
    manifest_key: str
    sha256: str | None
    storage_key: str | None
    media_type: str | None
    parser_name: str | None
    parser_version: str | None
    canonical_text: str
    page_starts: tuple[int, ...]
    pages: tuple[ParsedPage, ...]  # text is not stored here, only number/source/quality
    metadata: VersionMetadata
    states: tuple[tuple[IngestionState, str | None], ...]  # ingestion history, in order
    provisions: tuple[Provision, ...] = ()
    definitions: tuple[Definition, ...] = ()
    cross_references: tuple[CrossReference, ...] = ()
    flagged: tuple[FlaggedSpan, ...] = ()
    anomalies: tuple[SegmentationAnomaly, ...] = ()


class SyncAlreadyRunning(Exception):
    def __init__(self, job_id: str) -> None:
        super().__init__(job_id)
        self.job_id = job_id


class CorpusStore(Protocol):
    # ── writes (used only by the sync service) ──
    async def add_instrument(self, instrument: Instrument) -> bool:
        """Insert if absent. Returns False if it existed (never overwrites)."""
        ...

    async def save_version(self, version: NewVersion, at: datetime) -> None:
        """Insert a new content row with all its extractions. Raises if the ID exists."""
        ...

    async def append_metadata(
        self, version_id: str, metadata: VersionMetadata, at: datetime
    ) -> None: ...

    # ── sync jobs ──
    async def start_job(
        self, job_id: str, requested_by: str, idempotency_key: str | None, at: datetime
    ) -> SyncJob:
        """Create a running job. Raises SyncAlreadyRunning if one is running. If
        `idempotency_key` was used before, returns that job instead of creating one."""
        ...

    async def finish_job(
        self,
        job_id: str,
        status: SyncStatus,
        at: datetime,
        report: SyncReport | None,
        error: str | None,
    ) -> None: ...

    async def get_job(self, job_id: str) -> SyncJob | None: ...

    async def fail_running_jobs(self, at: datetime, reason: str) -> int:
        """Mark jobs left `running` by a crash as failed (called at startup)."""
        ...

    # ── reads ──
    async def get_instrument(self, instrument_id: str) -> Instrument | None: ...

    async def list_instruments(self) -> Sequence[Instrument]: ...

    async def list_versions(self, instrument_id: str | None = None) -> Sequence[VersionRecord]:
        """All stored rows (not only current), oldest first."""
        ...

    async def get_version(self, version_id: str) -> VersionRecord | None: ...

    async def canonical_text(self, version_id: str) -> str | None: ...

    async def pages(self, version_id: str) -> Sequence[ParsedPage]:
        """Per-page source and quality (ADR-008). Text is not kept per page: it is in the
        canonical text, so `text` is always empty here."""
        ...

    async def get_provision(self, provision_id: str) -> Provision | None: ...

    async def provisions(self, version_id: str) -> Sequence[Provision]: ...

    async def provisions_in(self, version_ids: Sequence[str]) -> Sequence[Provision]: ...

    async def definitions(
        self, version_ids: Sequence[str], term: str | None = None
    ) -> Sequence[Definition]:
        """Definitions in the given versions; `term` matches case-insensitively."""
        ...

    async def cross_references_from(self, provision_id: str) -> Sequence[CrossReference]: ...

    async def flagged_spans(self, version_id: str) -> Sequence[FlaggedSpan]: ...

    async def anomalies(self, version_id: str) -> Sequence[SegmentationAnomaly]: ...
