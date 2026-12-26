"""Module A: ask questions in a conversation (API_CONTRACTS; FR-04).

`POST /conversations/{id}/ask` returns the answer contract (RAG_DESIGN §4). With `?stream=true`
the same run is streamed as server-sent events: `status` and `node` while it works, then one
`answer` event with the contract. Only verified text is ever sent: nothing is streamed while the
model is still drafting. Another person's conversation is a 404.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import HTTPConnection

from financial_docs_copilot.agents.conversations import (
    Asked,
    ConversationBusy,
    ConversationNotFound,
    ConversationService,
    KeyReused,
    final_answer,
)
from financial_docs_copilot.agents.runner import Runner, RunView
from financial_docs_copilot.agents.state import QARequest
from financial_docs_copilot.api.deps import get_runner
from financial_docs_copilot.core.errors import (
    Conflict,
    DependencyUnavailable,
    IdempotencyConflict,
    NotFound,
    RateLimited,
)
from financial_docs_copilot.core.rate_limit import RateLimiter
from financial_docs_copilot.core.security import Principal, Role, require_role
from financial_docs_copilot.domain.evidence import AnswerStatus, ClaimKind

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])

Viewer = Annotated[Principal, Depends(require_role(Role.VIEWER))]


def get_conversations(conn: HTTPConnection) -> ConversationService:
    runtime = getattr(conn.app.state, "runtime", None)
    if runtime is None or runtime.conversations is None:
        raise DependencyUnavailable()
    service: ConversationService = runtime.conversations
    return service


def get_ask_limiter(conn: HTTPConnection) -> RateLimiter:
    limiter: RateLimiter = conn.app.state.ask_limiter
    return limiter


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class ConversationOut(_Out):
    conversation_id: str
    created_at: datetime


class AskScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument_ids: list[str] = Field(default_factory=list, max_length=50)


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=4000)
    as_of: date | None = Field(default=None, description="Defaults to today (UTC)")
    scope: AskScope = Field(default_factory=AskScope)


class CitationOut(_Out):
    instrument_id: str
    version_id: str
    provision_id: str
    provision_path: str
    page: int | None
    quote: str
    char_start: int = Field(description="Offsets of the quote in the version's text")
    char_end: int


class ClaimOut(_Out):
    claim_id: str
    text: str
    kind: ClaimKind
    citations: list[CitationOut]


class ConflictOut(_Out):
    claim_ids: list[str]
    instrument_ids: list[str]
    reason: str


class ApplicabilityOut(_Out):
    as_of: date
    instruments_considered: list[str]


class AnswerContract(_Out):
    conversation_id: str
    turn_id: str
    run_id: str
    status: AnswerStatus
    abstention_reason: str | None
    questions_answered: list[str] = Field(
        description="The question as understood: follow-ups made self-contained, parts split"
    )
    short_answer: str | None
    claims: list[ClaimOut]
    conflicts: list[ConflictOut]
    applicability: ApplicabilityOut
    limitations: list[str]
    follow_up_required: bool
    retrieval_trace_ids: list[str]
    note: str = (
        "Suggested answer for qualified human review. It is not legal advice, and no compliance "
        "determination is made."
    )


def _contract(asked: Asked, view: RunView) -> AnswerContract:
    answer = final_answer(view)
    evidence = {e.evidence_id: e for e in view.state.evidence} if view.state else {}
    claims: list[ClaimOut] = []
    for claim in answer.claims:
        citations: list[CitationOut] = []
        for c in claim.citations:
            item = evidence.get(c.evidence_id)
            if item is None or c.quote_start is None or c.quote_end is None:
                continue  # only verified citations have offsets
            p = item.provenance
            citations.append(
                CitationOut(
                    instrument_id=p.instrument_id,
                    version_id=p.version_id,
                    provision_id=p.provision_id,
                    provision_path=p.provision_path,
                    page=p.page,
                    quote=c.quote,
                    char_start=p.char_start + c.quote_start,
                    char_end=p.char_start + c.quote_end,
                )
            )
        if not citations:
            continue  # never show a claim without a verified citation (INV-08)
        claims.append(
            ClaimOut(
                claim_id=claim.claim_id, text=claim.statement, kind=claim.kind, citations=citations
            )
        )
    return AnswerContract(
        conversation_id=asked.turn.conversation_id,
        turn_id=asked.turn.turn_id,
        run_id=asked.run_id,
        status=answer.status,
        abstention_reason=answer.abstention_reason,
        questions_answered=list(view.state.sub_questions) if view.state else [],
        short_answer=answer.short_answer,
        claims=claims,
        conflicts=[
            ConflictOut(claim_ids=n.claim_ids, instrument_ids=n.instrument_ids, reason=n.reason)
            for n in answer.conflicts
        ],
        applicability=ApplicabilityOut(
            as_of=view.run.as_of,
            instruments_considered=sorted({e.provenance.instrument_id for e in evidence.values()}),
        ),
        limitations=answer.limitations,
        follow_up_required=answer.follow_up_required,
        retrieval_trace_ids=sorted(
            {e.retrieval_trace_id for e in evidence.values() if e.retrieval_trace_id}
        ),
    )


@router.post("", status_code=201, response_model=ConversationOut)
async def start_conversation(
    principal: Viewer, service: Annotated[ConversationService, Depends(get_conversations)]
) -> ConversationOut:
    conversation = await service.start(principal)
    return ConversationOut(
        conversation_id=conversation.conversation_id, created_at=conversation.created_at
    )


def _sse(event: Mapping[str, object]) -> str:
    kind = str(event.get("type", "message"))
    return f"event: {kind}\ndata: {json.dumps(event, sort_keys=True, default=str)}\n\n"


@router.post("/{conversation_id}/ask", response_model=AnswerContract)
async def ask(
    conversation_id: str,
    body: AskIn,
    principal: Viewer,
    service: Annotated[ConversationService, Depends(get_conversations)],
    runner: Annotated[Runner, Depends(get_runner)],
    limiter: Annotated[RateLimiter, Depends(get_ask_limiter)],
    response: Response,
    stream: Annotated[bool, Query()] = False,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)] = None,
) -> AnswerContract | StreamingResponse:
    """Ask a question. One question at a time per conversation (409 while one is running)."""
    if not limiter.allow(principal.tenant_id, principal.user_id):
        raise RateLimited()
    try:
        asked = await service.ask(
            principal,
            conversation_id,
            QARequest(question=body.question, instrument_ids=body.scope.instrument_ids),
            as_of=body.as_of,
            idempotency_key=(idempotency_key or "").strip() or None,
        )
    except ConversationNotFound:
        raise NotFound() from None
    except ConversationBusy:
        raise Conflict("The previous question in this conversation is still running.") from None
    except KeyReused:
        raise IdempotencyConflict() from None
    replayed = {} if asked.created else {"Idempotent-Replayed": "true"}

    # A run this process can't follow (a replay after a restart, or on another copy of the app)
    # is answered only if it has finished; before that it is a 409, streamed or not.
    if not stream or not runner.events.has_history(asked.run_id):
        try:
            view = await service.finish(principal, asked)
        except ConversationBusy:
            raise Conflict("This question is still being answered. Try again shortly.") from None
        if not stream:
            response.headers.update(replayed)
            return _contract(asked, view)

    async def events() -> AsyncIterator[str]:
        if runner.events.has_history(asked.run_id):
            async for event in runner.events.subscribe(asked.run_id):
                yield _sse(event)
        contract = _contract(asked, await service.finish(principal, asked))
        yield _sse({"type": "answer", **contract.model_dump(mode="json")})

    media: Literal["text/event-stream"] = "text/event-stream"
    return StreamingResponse(
        events(), media_type=media, headers={"Cache-Control": "no-cache", **replayed}
    )
