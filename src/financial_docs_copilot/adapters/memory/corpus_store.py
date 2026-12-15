"""In-memory `CorpusStore` for tests and `CHECKPOINTER=memory` dev runs. Same rules as the
Postgres store: content rows are insert-only, metadata and states are append-only."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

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
    low_quality_pages,
)
from financial_docs_copilot.ports.corpus_store import NewVersion, SyncAlreadyRunning


@dataclass
class _Version:
    new: NewVersion
    created_at: datetime
    metadata: list[tuple[datetime, VersionMetadata, int]] = field(default_factory=list)
    states: list[tuple[datetime, IngestionState]] = field(default_factory=list)


class InMemoryCorpusStore:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._instruments: dict[str, Instrument] = {}
        self._versions: dict[str, _Version] = {}
        self._provisions: dict[str, Provision] = {}
        self._jobs: dict[str, SyncJob] = {}
        self._metadata_seq = 0  # store-wide order of metadata entries (like a DB sequence)

    def _next_seq(self) -> int:
        self._metadata_seq += 1
        return self._metadata_seq

    # ── writes ──
    async def add_instrument(self, instrument: Instrument) -> bool:
        async with self._lock:
            if instrument.id in self._instruments:
                return False
            self._instruments[instrument.id] = instrument
            return True

    async def save_version(self, version: NewVersion, at: datetime) -> None:
        async with self._lock:
            if version.id in self._versions:
                msg = f"version {version.id} already stored"
                raise ValueError(msg)
            if version.instrument_id not in self._instruments:
                msg = f"unknown instrument {version.instrument_id}"
                raise ValueError(msg)
            row = _Version(version, at, [(at, version.metadata, self._next_seq())])
            row.states = [(at, state) for state, _ in version.states]
            self._versions[version.id] = row
            for p in version.provisions:
                self._provisions[p.id] = p

    async def append_metadata(
        self, version_id: str, metadata: VersionMetadata, at: datetime
    ) -> None:
        async with self._lock:
            self._versions[version_id].metadata.append((at, metadata, self._next_seq()))

    # ── jobs ──
    async def start_job(
        self, job_id: str, requested_by: str, idempotency_key: str | None, at: datetime
    ) -> SyncJob:
        async with self._lock:
            if idempotency_key is not None:
                for job in self._jobs.values():
                    if job.idempotency_key == idempotency_key:
                        return job
            for job in self._jobs.values():
                if job.status is SyncStatus.RUNNING:
                    raise SyncAlreadyRunning(job.id)
            job = SyncJob(
                id=job_id,
                status=SyncStatus.RUNNING,
                requested_by=requested_by,
                idempotency_key=idempotency_key,
                started_at=at,
            )
            self._jobs[job_id] = job
            return job

    async def finish_job(
        self,
        job_id: str,
        status: SyncStatus,
        at: datetime,
        report: SyncReport | None,
        error: str | None,
    ) -> None:
        async with self._lock:
            self._jobs[job_id] = self._jobs[job_id].model_copy(
                update={"status": status, "ended_at": at, "report": report, "error": error}
            )

    async def get_job(self, job_id: str) -> SyncJob | None:
        return self._jobs.get(job_id)

    async def fail_running_jobs(self, at: datetime, reason: str) -> int:
        running = [j.id for j in self._jobs.values() if j.status is SyncStatus.RUNNING]
        for job_id in running:
            await self.finish_job(job_id, SyncStatus.FAILED, at, None, reason)
        return len(running)

    # ── reads ──
    def _record(self, row: _Version) -> VersionRecord:
        new = row.new
        meta_at, meta, meta_seq = row.metadata[-1]
        unresolved = sum(1 for r in new.cross_references if not r.resolved)
        return VersionRecord(
            id=new.id,
            instrument_id=new.instrument_id,
            manifest_key=new.manifest_key,
            sha256=new.sha256,
            storage_key=new.storage_key,
            media_type=new.media_type,
            parser_name=new.parser_name,
            parser_version=new.parser_version,
            created_at=row.created_at,
            metadata=meta,
            metadata_recorded_at=meta_at,
            metadata_seq=meta_seq,
            ingestion_state=row.states[-1][1],
            page_count=len(new.pages),
            low_quality_pages=low_quality_pages(new.pages),
            provision_count=len(new.provisions),
            flagged_count=len(new.flagged),
            anomaly_count=len(new.anomalies),
            unresolved_reference_count=unresolved,
        )

    async def get_instrument(self, instrument_id: str) -> Instrument | None:
        return self._instruments.get(instrument_id)

    async def list_instruments(self) -> Sequence[Instrument]:
        return sorted(self._instruments.values(), key=lambda i: i.id)

    async def list_versions(self, instrument_id: str | None = None) -> Sequence[VersionRecord]:
        rows = sorted(self._versions.values(), key=lambda r: (r.created_at, r.new.id))
        return [
            self._record(r)
            for r in rows
            if instrument_id is None or r.new.instrument_id == instrument_id
        ]

    async def get_version(self, version_id: str) -> VersionRecord | None:
        row = self._versions.get(version_id)
        return self._record(row) if row else None

    async def canonical_text(self, version_id: str) -> str | None:
        row = self._versions.get(version_id)
        return row.new.canonical_text if row else None

    async def pages(self, version_id: str) -> Sequence[ParsedPage]:
        row = self._versions.get(version_id)
        return tuple(p.model_copy(update={"text": ""}) for p in row.new.pages) if row else ()

    async def get_provision(self, provision_id: str) -> Provision | None:
        return self._provisions.get(provision_id)

    async def provisions(self, version_id: str) -> Sequence[Provision]:
        row = self._versions.get(version_id)
        return row.new.provisions if row else ()

    async def provisions_in(self, version_ids: Sequence[str]) -> Sequence[Provision]:
        out: list[Provision] = []
        for vid in version_ids:
            out.extend(await self.provisions(vid))
        return out

    async def definitions(
        self, version_ids: Sequence[str], term: str | None = None
    ) -> Sequence[Definition]:
        wanted = term.casefold() if term is not None else None
        return [
            d
            for vid in version_ids
            if vid in self._versions
            for d in self._versions[vid].new.definitions
            if wanted is None or d.term.casefold() == wanted
        ]

    async def cross_references_from(self, provision_id: str) -> Sequence[CrossReference]:
        provision = self._provisions.get(provision_id)
        if provision is None:
            return ()
        row = self._versions[provision.version_id]
        return [r for r in row.new.cross_references if r.from_provision_id == provision_id]

    async def flagged_spans(self, version_id: str) -> Sequence[FlaggedSpan]:
        row = self._versions.get(version_id)
        return row.new.flagged if row else ()

    async def anomalies(self, version_id: str) -> Sequence[SegmentationAnomaly]:
        row = self._versions.get(version_id)
        return row.new.anomalies if row else ()
