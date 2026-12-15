"""Regulatory corpus API (knowledge plane, M2). Public regulatory data: any authenticated
principal may read it; only an admin may sync it (API_CONTRACTS: Regulatory corpus).

`GET /corpus/sync/{job_id}` is an addition to the contract so the 202 from `POST /corpus/sync`
can be followed (a sync isn't an agent run, so `GET /runs/{id}` doesn't apply).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, ConfigDict
from starlette.requests import HTTPConnection

from financial_docs_copilot.core.errors import (
    BadRequest,
    Conflict,
    DependencyUnavailable,
    NotFound,
)
from financial_docs_copilot.core.security import Principal, Role, require_role
from financial_docs_copilot.domain.corpus import (
    IngestionState,
    InstrumentType,
    ProvisionKind,
    SyncReport,
    SyncStatus,
    VersionRecord,
    VersionStatus,
    build_catalogue,
    current_versions,
)
from financial_docs_copilot.domain.versioning import resolve_in_force
from financial_docs_copilot.ports.corpus_store import CorpusStore, SyncAlreadyRunning
from financial_docs_copilot.services.corpus_sync_jobs import CorpusSyncService

router = APIRouter(prefix="/api/v1", tags=["corpus"])

Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]
Viewer = Annotated[Principal, Depends(require_role(Role.VIEWER))]


def get_corpus_store(conn: HTTPConnection) -> CorpusStore:
    runtime = getattr(conn.app.state, "runtime", None)
    if runtime is None or runtime.corpus is None:
        raise DependencyUnavailable()
    store: CorpusStore = runtime.corpus.store
    return store


def get_sync_service(conn: HTTPConnection) -> CorpusSyncService:
    runtime = getattr(conn.app.state, "runtime", None)
    if runtime is None or runtime.corpus is None:
        raise DependencyUnavailable()
    service: CorpusSyncService = runtime.corpus.sync
    return service


Store = Annotated[CorpusStore, Depends(get_corpus_store)]
SyncService = Annotated[CorpusSyncService, Depends(get_sync_service)]


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


# ───────────────────────────── sync ─────────────────────────────


class SyncAccepted(_Out):
    job_id: str
    status: SyncStatus


class SyncJobOut(_Out):
    job_id: str
    status: SyncStatus
    started_at: datetime
    ended_at: datetime | None
    report: SyncReport | None
    error: str | None


@router.post("/corpus/sync", status_code=202, response_model=SyncAccepted)
async def start_sync(
    principal: Admin,
    service: SyncService,
    response: Response,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)] = None,
) -> SyncAccepted:
    """Ingest or refresh the corpus from the manifest. Re-syncing unchanged files is a no-op."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequest("The Idempotency-Key header is required.")
    try:
        job, created = await service.start(principal, idempotency_key)
    except SyncAlreadyRunning as exc:
        raise Conflict(
            "A corpus sync is already running.", details={"job_id": exc.job_id}
        ) from None
    if not created:
        response.headers["Idempotent-Replayed"] = "true"
    return SyncAccepted(job_id=job.id, status=job.status)


@router.get("/corpus/sync/{job_id}", response_model=SyncJobOut)
async def get_sync(job_id: str, principal: Admin, store: Store) -> SyncJobOut:
    job = await store.get_job(job_id)
    if job is None:
        raise NotFound()
    return SyncJobOut(
        job_id=job.id,
        status=job.status,
        started_at=job.started_at,
        ended_at=job.ended_at,
        report=job.report,
        error=job.error,
    )


# ───────────────────────────── instruments ─────────────────────────────


class AsOfState(_Out):
    as_of: date
    state: str  # in_force | needs_review | not_in_force
    version_id: str | None
    reasons: list[str]


class CurrentVersionOut(_Out):
    version_id: str
    version_label: str
    stated_status: VersionStatus
    verified: bool


class InstrumentOut(_Out):
    instrument_id: str
    issuer: str
    instrument_type: InstrumentType
    title: str
    reference_no: str | None
    jurisdiction: str
    topic_tags: list[str]
    versions: list[CurrentVersionOut]
    as_of: AsOfState | None = None


class InstrumentList(_Out):
    instruments: list[InstrumentOut]


@router.get("/instruments", response_model=InstrumentList)
async def list_instruments(
    principal: Viewer,
    store: Store,
    issuer: Annotated[str | None, Query(max_length=200)] = None,
    type: Annotated[InstrumentType | None, Query()] = None,
    status: Annotated[VersionStatus | None, Query()] = None,
    as_of: Annotated[date | None, Query()] = None,
) -> InstrumentList:
    """Instruments with their current versions. `status` filters on the status the source
    states; `as_of` adds whether each instrument applies on that date (never guessed:
    uncertain cases are `needs_review`)."""
    records = await store.list_versions()
    current = current_versions(records)
    by_instrument: dict[str, list[VersionRecord]] = {}
    for r in current:
        by_instrument.setdefault(r.instrument_id, []).append(r)
    resolution = None
    if as_of is not None:
        versions, relations = build_catalogue(records)
        resolution = resolve_in_force(versions, relations, by_instrument.keys(), as_of)
    out: list[InstrumentOut] = []
    for inst in await store.list_instruments():
        rows = by_instrument.get(inst.id, [])
        if issuer is not None and inst.issuer.casefold() != issuer.casefold():
            continue
        if type is not None and inst.instrument_type is not type:
            continue
        if status is not None and all(r.metadata.status is not status for r in rows):
            continue
        state = None
        if resolution is not None and as_of is not None:
            in_force = [v for v in resolution.in_force if v.instrument_id == inst.id]
            review = [v for v in resolution.needs_review if v.instrument_id == inst.id]
            if in_force:
                state = AsOfState(
                    as_of=as_of, state="in_force", version_id=in_force[0].version_id, reasons=[]
                )
            elif review:
                state = AsOfState(
                    as_of=as_of,
                    state="needs_review",
                    version_id=None,
                    reasons=[f"{r.reason}: {r.detail}" for r in review],
                )
            else:
                excluded = [v for v in resolution.excluded if v.instrument_id == inst.id]
                state = AsOfState(
                    as_of=as_of,
                    state="not_in_force",
                    version_id=None,
                    reasons=[f"{e.reason}: {e.detail}" for e in excluded],
                )
        out.append(
            InstrumentOut(
                instrument_id=inst.id,
                issuer=inst.issuer,
                instrument_type=inst.instrument_type,
                title=inst.title,
                reference_no=inst.reference_no,
                jurisdiction=inst.jurisdiction,
                topic_tags=list(inst.topic_tags),
                versions=[
                    CurrentVersionOut(
                        version_id=r.id,
                        version_label=r.metadata.version_label,
                        stated_status=r.metadata.status,
                        verified=r.metadata.verified,
                    )
                    for r in rows
                ],
                as_of=state,
            )
        )
    return InstrumentList(instruments=out)


class VersionOut(_Out):
    version_id: str
    manifest_key: str
    version_label: str
    current: bool
    stated_status: VersionStatus
    verified: bool
    effective_from: date | None
    effective_from_text: str | None
    effective_to: date | None
    source_url: str | None
    reuse_terms: str | None
    sha256: str | None
    media_type: str | None
    parser: str | None
    ingested_at: datetime
    metadata_recorded_at: datetime
    ingestion_state: IngestionState
    page_count: int
    low_quality_pages: list[int]
    provision_count: int
    flagged_count: int
    anomaly_count: int
    unresolved_reference_count: int
    notes: list[str]


class VersionList(_Out):
    instrument_id: str
    versions: list[VersionOut]


@router.get("/instruments/{instrument_id}/versions", response_model=VersionList)
async def list_versions(instrument_id: str, principal: Viewer, store: Store) -> VersionList:
    """Every stored version row, oldest first, including rows replaced by a newer file or a
    newer extraction (they are kept, never overwritten)."""
    if await store.get_instrument(instrument_id) is None:
        raise NotFound()
    records = await store.list_versions(instrument_id)
    current_ids = {r.id for r in current_versions(records)}
    return VersionList(
        instrument_id=instrument_id,
        versions=[
            VersionOut(
                version_id=r.id,
                manifest_key=r.manifest_key,
                version_label=r.metadata.version_label,
                current=r.id in current_ids,
                stated_status=r.metadata.status,
                verified=r.metadata.verified,
                effective_from=r.metadata.effective_from,
                effective_from_text=r.metadata.effective_from_text,
                effective_to=r.metadata.effective_to,
                source_url=r.metadata.source_url,
                reuse_terms=r.metadata.reuse_terms,
                sha256=r.sha256,
                media_type=r.media_type,
                parser=f"{r.parser_name} {r.parser_version}" if r.parser_name else None,
                ingested_at=r.created_at,
                metadata_recorded_at=r.metadata_recorded_at,
                ingestion_state=r.ingestion_state,
                page_count=r.page_count,
                low_quality_pages=list(r.low_quality_pages),
                provision_count=r.provision_count,
                flagged_count=r.flagged_count,
                anomaly_count=r.anomaly_count,
                unresolved_reference_count=r.unresolved_reference_count,
                notes=list(r.metadata.notes),
            )
            for r in records
        ],
    )


# ───────────────────────────── provisions ─────────────────────────────


class ProvisionRefOut(_Out):
    provision_id: str
    path: str
    heading: str | None


class DefinitionOut(_Out):
    definition_id: str
    term: str
    provision_id: str
    scope_provision_id: str | None


class ReferenceOut(_Out):
    raw_text: str
    target_ref: str
    target_instrument_id: str | None
    external_instrument_ref: str | None
    to_provision_id: str | None
    resolved: bool


class ProvisionOut(_Out):
    provision_id: str
    instrument_id: str
    version_id: str
    version_label: str
    stated_status: VersionStatus
    verified: bool
    kind: ProvisionKind
    path: str
    label: str
    heading: str | None
    text: str
    page_start: int
    page_end: int
    char_start: int
    char_end: int
    ancestors: list[ProvisionRefOut]
    definitions_in_scope: list[DefinitionOut]
    cross_references: list[ReferenceOut]


@router.get("/provisions/{provision_id}", response_model=ProvisionOut)
async def get_provision(provision_id: str, principal: Viewer, store: Store) -> ProvisionOut:
    """A stored provision with its full text (including sub-provisions), ancestors, the
    definitions that apply to it, and its cross-references. This is a catalogue lookup: it
    doesn't decide whether the provision applies on a date (see `as_of` on /instruments)."""
    p = await store.get_provision(provision_id)
    if p is None:
        raise NotFound()
    version = await store.get_version(p.version_id)
    canonical = await store.canonical_text(p.version_id)
    if version is None or canonical is None:
        raise NotFound()
    ancestors: list[ProvisionRefOut] = []
    current = p
    while current.parent_id is not None:
        parent = await store.get_provision(current.parent_id)
        if parent is None:
            break
        ancestors.append(
            ProvisionRefOut(provision_id=parent.id, path=parent.path, heading=parent.heading)
        )
        current = parent
    scope_ids = {p.id, *(a.provision_id for a in ancestors)}
    in_scope = [
        d
        for d in await store.definitions([p.version_id])
        if d.scope_provision_id is None or d.scope_provision_id in scope_ids
    ]
    refs = await store.cross_references_from(p.id)
    return ProvisionOut(
        provision_id=p.id,
        instrument_id=version.instrument_id,
        version_id=p.version_id,
        version_label=version.metadata.version_label,
        stated_status=version.metadata.status,
        verified=version.metadata.verified,
        kind=p.kind,
        path=p.path,
        label=p.label,
        heading=p.heading,
        text=canonical[p.char_start : p.subtree_char_end],
        page_start=p.page_start,
        page_end=p.page_end,
        char_start=p.char_start,
        char_end=p.subtree_char_end,
        ancestors=ancestors,
        definitions_in_scope=[
            DefinitionOut(
                definition_id=d.id,
                term=d.term,
                provision_id=d.provision_id,
                scope_provision_id=d.scope_provision_id,
            )
            for d in in_scope
        ],
        cross_references=[
            ReferenceOut(
                raw_text=" ".join(r.raw_text.split()),
                target_ref=r.target_ref,
                target_instrument_id=r.target_instrument_id,
                external_instrument_ref=r.external_instrument_ref,
                to_provision_id=r.to_provision_id,
                resolved=r.resolved,
            )
            for r in refs
        ],
    )
