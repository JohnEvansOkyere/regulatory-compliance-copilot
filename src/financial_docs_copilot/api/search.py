"""`POST /api/v1/search` (API_CONTRACTS: Regulatory corpus, M3): ranked evidence with
provenance and a `retrieval_trace_id`. Retrieval only: no answer is generated.

The tenant comes from the caller's principal, never from the request body (INV-13). Results
carry ranks, never scores (INV-09). A question may quote internal policy, so it is never
logged or stored; the trace keeps its hash (INV-15).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import HTTPConnection

from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.core.errors import DependencyUnavailable
from financial_docs_copilot.core.security import Principal, Role, require_role
from financial_docs_copilot.domain.retrieval import RetrievalRequest, RetrievedEvidence
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService

router = APIRouter(prefix="/api/v1", tags=["search"])

Viewer = Annotated[Principal, Depends(require_role(Role.VIEWER))]


def get_retrieval(conn: HTTPConnection) -> RetrievalService:
    runtime = getattr(conn.app.state, "runtime", None)
    if runtime is None or runtime.corpus is None:
        raise DependencyUnavailable("The regulatory corpus is not available.")
    service: RetrievalService = runtime.corpus.retrieval
    return service


def get_clock(conn: HTTPConnection) -> Clock:
    clock: Clock = conn.app.state.clock
    return clock


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    as_of: date | None = Field(default=None, description="Defaults to today (UTC)")
    instrument_ids: list[str] = Field(default_factory=list, max_length=50)
    top_k: int = Field(default=10, ge=1, le=50)


class EvidenceOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Literal["hit", "definition", "cross_reference"]
    rank: int
    evidence_id: str
    instrument_id: str
    version_id: str
    provision_id: str
    path: str
    heading: str | None
    breadcrumb: list[str]
    page: int | None
    char_start: int
    char_end: int
    text: str
    matched_reference: str | None
    via: str | None


class SearchOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    retrieval_trace_id: str
    as_of: date
    hits: list[EvidenceOut]
    context: list[EvidenceOut]
    note: str = (
        "Retrieved regulatory text for qualified human review. Ranks order results; they are "
        "not confidence. No compliance determination is made."
    )


def _out(item: RetrievedEvidence) -> EvidenceOut:
    p = item.evidence.provenance
    return EvidenceOut(
        role=item.role,
        rank=item.rank,
        evidence_id=item.evidence.evidence_id,
        instrument_id=p.instrument_id,
        version_id=p.version_id,
        provision_id=p.provision_id,
        path=p.provision_path,
        heading=item.heading,
        breadcrumb=list(item.breadcrumb),
        page=p.page,
        char_start=p.char_start,
        char_end=p.char_end,
        text=item.evidence.text,
        matched_reference=item.matched_reference,
        via=item.via,
    )


@router.post("/search", response_model=SearchOut)
async def search(
    body: SearchIn,
    principal: Viewer,
    service: Annotated[RetrievalService, Depends(get_retrieval)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> SearchOut:
    """Search the regulatory corpus as it stood on `as_of`: in-force provisions only."""
    as_of = body.as_of or clock.now().date()
    result = await service.search(
        RetrievalRequest(
            query=body.query,
            as_of=as_of,
            tenant_id=principal.tenant_id,
            instrument_ids=tuple(body.instrument_ids),
            config=service.default_config(top_k=body.top_k),
        )
    )
    return SearchOut(
        retrieval_trace_id=result.trace.trace_id,
        as_of=as_of,
        hits=[_out(h) for h in result.hits],
        context=[_out(c) for c in result.context],
    )
