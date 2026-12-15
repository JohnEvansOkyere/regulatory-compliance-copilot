"""`CorpusStore` on Postgres (Alembic `0003`). Knowledge-plane rows are inserted only; the
migration's triggers reject UPDATE/DELETE on them (INV-14). Only sync-job status is updated."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from financial_docs_copilot.adapters.persistence.tables import (
    corpus_sync_jobs,
    cross_references,
    definitions,
    flagged_spans,
    ingestion_events,
    instrument_versions,
    instruments,
    provisions,
    segmentation_anomalies,
    version_metadata,
)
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


def _instrument(row: Any) -> Instrument:
    return Instrument(
        id=row.id,
        issuer=row.issuer,
        instrument_type=row.instrument_type,
        title=row.title,
        reference_no=row.reference_no,
        jurisdiction=row.jurisdiction,
        topic_tags=tuple(row.topic_tags),
    )


def _provision(row: Any) -> Provision:
    return Provision(
        id=row.id,
        version_id=row.version_id,
        parent_id=row.parent_id,
        kind=row.kind,
        path=row.path,
        label=row.label,
        heading=row.heading,
        text=row.text,
        page_start=row.page_start,
        page_end=row.page_end,
        char_start=row.char_start,
        char_end=row.char_end,
        subtree_char_end=row.subtree_char_end,
        depth=row.depth,
        content_hash=row.content_hash,
    )


def _definition(row: Any) -> Definition:
    return Definition(
        id=row.id,
        version_id=row.version_id,
        term=row.term,
        provision_id=row.provision_id,
        scope_provision_id=row.scope_provision_id,
        text=row.text,
        char_start=row.char_start,
        char_end=row.char_end,
    )


def _reference(row: Any) -> CrossReference:
    return CrossReference(
        id=row.id,
        version_id=row.version_id,
        from_provision_id=row.from_provision_id,
        raw_text=row.raw_text,
        char_start=row.char_start,
        char_end=row.char_end,
        target_instrument_id=row.target_instrument_id,
        external_instrument_ref=row.external_instrument_ref,
        target_version_hint=row.target_version_hint,
        target_ref=row.target_ref,
        to_provision_id=row.to_provision_id,
    )


def _job(row: Any) -> SyncJob:
    return SyncJob(
        id=row.id,
        status=row.status,
        requested_by=row.requested_by,
        idempotency_key=row.idempotency_key,
        started_at=row.started_at,
        ended_at=row.ended_at,
        report=SyncReport.model_validate(row.report) if row.report is not None else None,
        error=row.error,
    )


class SqlCorpusStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @classmethod
    def from_url(cls, url: str) -> SqlCorpusStore:
        return cls(create_async_engine(url, pool_pre_ping=True))

    async def aclose(self) -> None:
        await self._engine.dispose()

    # ── writes ──
    async def add_instrument(self, instrument: Instrument) -> bool:
        async with self._engine.begin() as conn:
            exists = await conn.scalar(
                select(func.count())
                .select_from(instruments)
                .where(instruments.c.id == instrument.id)
            )
            if exists:
                return False
            await conn.execute(
                insert(instruments).values(
                    id=instrument.id,
                    issuer=instrument.issuer,
                    instrument_type=instrument.instrument_type.value,
                    title=instrument.title,
                    reference_no=instrument.reference_no,
                    jurisdiction=instrument.jurisdiction,
                    topic_tags=list(instrument.topic_tags),
                    created_at=func.now(),
                )
            )
            return True

    async def save_version(self, version: NewVersion, at: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(instrument_versions).values(
                    id=version.id,
                    instrument_id=version.instrument_id,
                    manifest_key=version.manifest_key,
                    sha256=version.sha256,
                    storage_key=version.storage_key,
                    media_type=version.media_type,
                    parser_name=version.parser_name,
                    parser_version=version.parser_version,
                    canonical_text=version.canonical_text,
                    page_starts=list(version.page_starts),
                    pages=[
                        {"number": p.number, "source": p.source.value, "quality": p.quality}
                        for p in version.pages
                    ],
                    created_at=at,
                )
            )
            await self._insert_metadata(conn, version.id, version.metadata, at)
            for state, detail in version.states:
                await conn.execute(
                    insert(ingestion_events).values(
                        version_id=version.id, state=state.value, detail=detail, recorded_at=at
                    )
                )
            if version.provisions:
                await conn.execute(
                    insert(provisions),
                    [p.model_dump(mode="json") for p in version.provisions],
                )
            if version.definitions:
                await conn.execute(
                    insert(definitions),
                    [d.model_dump(mode="json") for d in version.definitions],
                )
            if version.cross_references:
                await conn.execute(
                    insert(cross_references),
                    [r.model_dump(mode="json") for r in version.cross_references],
                )
            if version.flagged:
                await conn.execute(
                    insert(flagged_spans),
                    [f.model_dump(mode="json") for f in version.flagged],
                )
            if version.anomalies:
                await conn.execute(
                    insert(segmentation_anomalies),
                    [a.model_dump(mode="json") for a in version.anomalies],
                )

    async def _insert_metadata(
        self, conn: AsyncConnection, version_id: str, metadata: VersionMetadata, at: datetime
    ) -> None:
        await conn.execute(
            insert(version_metadata).values(
                version_id=version_id,
                metadata_json=metadata.model_dump(mode="json"),
                fingerprint=metadata.fingerprint(),
                recorded_at=at,
            )
        )

    async def append_metadata(
        self, version_id: str, metadata: VersionMetadata, at: datetime
    ) -> None:
        async with self._engine.begin() as conn:
            await self._insert_metadata(conn, version_id, metadata, at)

    # ── jobs ──
    async def start_job(
        self, job_id: str, requested_by: str, idempotency_key: str | None, at: datetime
    ) -> SyncJob:
        async with self._engine.begin() as conn:
            if idempotency_key is not None:
                row = (
                    await conn.execute(
                        select(corpus_sync_jobs).where(
                            corpus_sync_jobs.c.idempotency_key == idempotency_key
                        )
                    )
                ).first()
                if row is not None:
                    return _job(row)
            running = (
                await conn.execute(
                    select(corpus_sync_jobs.c.id).where(corpus_sync_jobs.c.status == "running")
                )
            ).first()
            if running is not None:
                raise SyncAlreadyRunning(running.id)
            try:
                await conn.execute(
                    insert(corpus_sync_jobs).values(
                        id=job_id,
                        status=SyncStatus.RUNNING.value,
                        requested_by=requested_by,
                        idempotency_key=idempotency_key,
                        started_at=at,
                    )
                )
            except IntegrityError as exc:  # lost a race with another starter
                raise SyncAlreadyRunning(job_id) from exc
        return SyncJob(
            id=job_id,
            status=SyncStatus.RUNNING,
            requested_by=requested_by,
            idempotency_key=idempotency_key,
            started_at=at,
        )

    async def finish_job(
        self,
        job_id: str,
        status: SyncStatus,
        at: datetime,
        report: SyncReport | None,
        error: str | None,
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                update(corpus_sync_jobs)
                .where(corpus_sync_jobs.c.id == job_id)
                .values(
                    status=status.value,
                    ended_at=at,
                    report=report.model_dump(mode="json") if report is not None else None,
                    error=error,
                )
            )

    async def get_job(self, job_id: str) -> SyncJob | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(corpus_sync_jobs).where(corpus_sync_jobs.c.id == job_id))
            ).first()
        return _job(row) if row is not None else None

    async def fail_running_jobs(self, at: datetime, reason: str) -> int:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                update(corpus_sync_jobs)
                .where(corpus_sync_jobs.c.status == SyncStatus.RUNNING.value)
                .values(status=SyncStatus.FAILED.value, ended_at=at, error=reason)
            )
        return int(result.rowcount or 0)

    # ── reads ──
    async def get_instrument(self, instrument_id: str) -> Instrument | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(instruments).where(instruments.c.id == instrument_id))
            ).first()
        return _instrument(row) if row is not None else None

    async def list_instruments(self) -> Sequence[Instrument]:
        async with self._engine.connect() as conn:
            rows = (await conn.execute(select(instruments).order_by(instruments.c.id))).all()
        return [_instrument(r) for r in rows]

    async def _records(self, where: Any | None) -> list[VersionRecord]:
        cols = [c for c in instrument_versions.c if c.name != "canonical_text"]
        query = select(*cols).order_by(instrument_versions.c.created_at, instrument_versions.c.id)
        if where is not None:
            query = query.where(where)
        async with self._engine.connect() as conn:
            rows = (await conn.execute(query)).all()
            if not rows:
                return []
            ids = [r.id for r in rows]
            meta: dict[str, tuple[datetime, VersionMetadata, int]] = {}
            for m in (
                await conn.execute(
                    select(version_metadata)
                    .where(version_metadata.c.version_id.in_(ids))
                    .order_by(version_metadata.c.seq)
                )
            ).all():
                meta[m.version_id] = (
                    m.recorded_at,
                    VersionMetadata.model_validate(m.metadata_json),
                    int(m.seq),
                )
            states: dict[str, IngestionState] = {}
            for e in (
                await conn.execute(
                    select(ingestion_events.c.version_id, ingestion_events.c.state)
                    .where(ingestion_events.c.version_id.in_(ids))
                    .order_by(ingestion_events.c.seq)
                )
            ).all():
                states[e.version_id] = IngestionState(e.state)
            counts: dict[str, dict[str, int]] = defaultdict(dict)
            for name, table in (
                ("provisions", provisions),
                ("flagged", flagged_spans),
                ("anomalies", segmentation_anomalies),
            ):
                for vid, n in (
                    await conn.execute(
                        select(table.c.version_id, func.count())
                        .where(table.c.version_id.in_(ids))
                        .group_by(table.c.version_id)
                    )
                ).all():
                    counts[vid][name] = int(n)
            for vid, n in (
                await conn.execute(
                    select(cross_references.c.version_id, func.count())
                    .where(cross_references.c.version_id.in_(ids))
                    .where(cross_references.c.to_provision_id.is_(None))
                    .group_by(cross_references.c.version_id)
                )
            ).all():
                counts[vid]["unresolved"] = int(n)
        out: list[VersionRecord] = []
        for r in rows:
            recorded_at, metadata, metadata_seq = meta[r.id]
            pages = [ParsedPage.model_validate({**p, "text": ""}) for p in r.pages]
            c = counts.get(r.id, {})
            out.append(
                VersionRecord(
                    id=r.id,
                    instrument_id=r.instrument_id,
                    manifest_key=r.manifest_key,
                    sha256=r.sha256,
                    storage_key=r.storage_key,
                    media_type=r.media_type,
                    parser_name=r.parser_name,
                    parser_version=r.parser_version,
                    created_at=r.created_at,
                    metadata=metadata,
                    metadata_recorded_at=recorded_at,
                    metadata_seq=metadata_seq,
                    ingestion_state=states[r.id],
                    page_count=len(pages),
                    low_quality_pages=low_quality_pages(pages),
                    provision_count=c.get("provisions", 0),
                    flagged_count=c.get("flagged", 0),
                    anomaly_count=c.get("anomalies", 0),
                    unresolved_reference_count=c.get("unresolved", 0),
                )
            )
        return out

    async def list_versions(self, instrument_id: str | None = None) -> Sequence[VersionRecord]:
        where = instrument_versions.c.instrument_id == instrument_id if instrument_id else None
        return await self._records(where)

    async def get_version(self, version_id: str) -> VersionRecord | None:
        found = await self._records(instrument_versions.c.id == version_id)
        return found[0] if found else None

    async def canonical_text(self, version_id: str) -> str | None:
        async with self._engine.connect() as conn:
            value = await conn.scalar(
                select(instrument_versions.c.canonical_text).where(
                    instrument_versions.c.id == version_id
                )
            )
        return str(value) if value is not None else None

    async def pages(self, version_id: str) -> Sequence[ParsedPage]:
        async with self._engine.connect() as conn:
            value = await conn.scalar(
                select(instrument_versions.c.pages).where(instrument_versions.c.id == version_id)
            )
        return tuple(ParsedPage.model_validate({**p, "text": ""}) for p in value or ())

    async def get_provision(self, provision_id: str) -> Provision | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(provisions).where(provisions.c.id == provision_id))
            ).first()
        return _provision(row) if row is not None else None

    async def provisions(self, version_id: str) -> Sequence[Provision]:
        return await self.provisions_in([version_id])

    async def provisions_in(self, version_ids: Sequence[str]) -> Sequence[Provision]:
        if not version_ids:
            return []
        order = {vid: i for i, vid in enumerate(version_ids)}
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(provisions)
                    .where(provisions.c.version_id.in_(list(version_ids)))
                    .order_by(provisions.c.char_start)
                )
            ).all()
        return sorted(
            (_provision(r) for r in rows), key=lambda p: (order[p.version_id], p.char_start)
        )

    async def definitions(
        self, version_ids: Sequence[str], term: str | None = None
    ) -> Sequence[Definition]:
        if not version_ids:
            return []
        query = select(definitions).where(definitions.c.version_id.in_(list(version_ids)))
        if term is not None:
            query = query.where(func.lower(definitions.c.term) == term.lower())
        async with self._engine.connect() as conn:
            rows = (await conn.execute(query.order_by(definitions.c.char_start))).all()
        order = {vid: i for i, vid in enumerate(version_ids)}
        return sorted(
            (_definition(r) for r in rows), key=lambda d: (order[d.version_id], d.char_start)
        )

    async def cross_references_from(self, provision_id: str) -> Sequence[CrossReference]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(cross_references)
                    .where(cross_references.c.from_provision_id == provision_id)
                    .order_by(cross_references.c.char_start, cross_references.c.target_ref)
                )
            ).all()
        return [_reference(r) for r in rows]

    async def flagged_spans(self, version_id: str) -> Sequence[FlaggedSpan]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(flagged_spans)
                    .where(flagged_spans.c.version_id == version_id)
                    .order_by(flagged_spans.c.char_start)
                )
            ).all()
        return [
            FlaggedSpan(
                version_id=r.version_id,
                char_start=r.char_start,
                char_end=r.char_end,
                page=r.page,
                reason=r.reason,
            )
            for r in rows
        ]

    async def anomalies(self, version_id: str) -> Sequence[SegmentationAnomaly]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(segmentation_anomalies)
                    .where(segmentation_anomalies.c.version_id == version_id)
                    .order_by(segmentation_anomalies.c.char_start)
                )
            ).all()
        return [
            SegmentationAnomaly(
                version_id=r.version_id,
                char_start=r.char_start,
                page=r.page,
                reason=r.reason,
                detail=r.detail,
            )
            for r in rows
        ]
