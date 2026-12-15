"""Runs API (M1): a dev-only generic launcher, run inspection, and the live event stream.

Responses carry IDs, enums, counts and timings, never document text or model output (INV-12,
INV-15). Another tenant's run is a 404 (API_CONTRACTS: never reveal it exists).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from financial_docs_copilot.agents.runner import (
    IdempotencyMismatch,
    ReportAsOfMismatch,
    Runner,
    RunNotFound,
    SourceRunUnavailable,
)
from financial_docs_copilot.agents.state import TaskRequest
from financial_docs_copilot.api.deps import get_runner
from financial_docs_copilot.core.config import DEV_TOKEN_ENVS, Settings, get_settings
from financial_docs_copilot.core.errors import (
    BadRequest,
    Conflict,
    IdempotencyConflict,
    NotFound,
    ValidationFailed,
)
from financial_docs_copilot.core.security import Principal, Role, require_role
from financial_docs_copilot.domain.runtime import NodeMode, StepKind, StepOutcome

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])

Analyst = Annotated[Principal, Depends(require_role(Role.ANALYST))]
Viewer = Annotated[Principal, Depends(require_role(Role.VIEWER))]
RunnerDep = Annotated[Runner, Depends(get_runner)]


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class LaunchRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: TaskRequest
    as_of: date | None = None


class RunAccepted(_Out):
    run_id: str
    status: str


class StepOut(_Out):
    step_id: str
    node: str
    mode: NodeMode
    kind: StepKind
    tool: str | None
    model: str | None
    prompt_version: str | None
    tokens_in: int
    tokens_out: int
    latency_ms: int
    outcome: StepOutcome
    item_id: str | None
    created_at: datetime


class FindingOut(_Out):
    finding_id: str
    obligation_id: str
    coverage: str
    suggested_risk: str | None
    review_status: str
    needs_human_review: bool


class RunSummary(_Out):
    """Counts and IDs only. Full results get their own endpoints in M4 to M8."""

    plan: list[dict[str, str]] = Field(default_factory=list)
    obligations: int = 0
    policy_segments: int = 0
    evidence: int = 0
    findings: list[FindingOut] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)
    draft_tasks: list[dict[str, str]] = Field(default_factory=list)
    answer_claim_ids: list[str] = Field(default_factory=list)
    answer_abstained: bool | None = None
    report: dict[str, str | int] | None = None
    approvals: list[dict[str, str]] = Field(default_factory=list)
    errors: list[dict[str, str | None]] = Field(default_factory=list)


class RunOut(_Out):
    run_id: str
    task_type: str
    status: str
    graph_version: str
    as_of: date
    started_at: datetime
    updated_at: datetime
    ended_at: datetime | None
    budget: dict[str, object]
    totals: dict[str, int]
    steps: list[StepOut]
    summary: RunSummary


@router.post("", status_code=202, response_model=RunAccepted)
async def launch_run(
    body: LaunchRunBody,
    principal: Analyst,
    runner: RunnerDep,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)] = None,
) -> RunAccepted:
    """Dev-only generic launcher for the four task types (M1). Product endpoints arrive later."""
    if settings.app_env not in DEV_TOKEN_ENVS:
        raise NotFound()
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequest("The Idempotency-Key header is required.")
    try:
        run, created = await runner.launch(
            principal, body.request, as_of=body.as_of, idempotency_key=idempotency_key
        )
    except IdempotencyMismatch:
        raise IdempotencyConflict() from None
    except ReportAsOfMismatch:
        raise ValidationFailed(
            "A report uses its source run's as-of date; omit as_of or pass the same date."
        ) from None
    except SourceRunUnavailable:
        raise Conflict("The source run is not a completed run of the right type.") from None
    if not created:
        response.headers["Idempotent-Replayed"] = "true"
    return RunAccepted(run_id=run.run_id, status=run.status)


@router.get("/{run_id}", response_model=RunOut)
async def get_run(run_id: str, principal: Viewer, runner: RunnerDep) -> RunOut:
    try:
        view = await runner.view(principal, run_id)
    except RunNotFound:
        raise NotFound() from None
    steps = await runner.steps(principal, run_id)
    state = view.state
    summary = RunSummary()
    if state is not None:
        summary = RunSummary(
            plan=[{"node": s.node, "status": s.status} for s in state.plan],
            obligations=len(state.obligations),
            policy_segments=len(state.policy_segments),
            evidence=len(state.evidence),
            findings=[FindingOut.model_validate(f, from_attributes=True) for f in state.findings],
            changes=[c.change_id for c in state.changes],
            draft_tasks=[{"draft_id": t.draft_id, "status": t.status} for t in state.draft_tasks],
            answer_claim_ids=[c.claim_id for c in state.answer.claims] if state.answer else [],
            answer_abstained=state.answer.abstained if state.answer else None,
            report=(
                {
                    "report_id": state.report.report_id,
                    "status": state.report.status,
                    "decision_language_violations": state.report.decision_language_violations,
                }
                if state.report
                else None
            ),
            approvals=[
                {"approval_id": a.approval_id, "decision": a.decision, "approver_id": a.approver_id}
                for a in state.approvals
            ],
            errors=[{"code": e.code, "node": e.node, "item_id": e.item_id} for e in state.errors],
        )
    run = view.run
    return RunOut(
        run_id=run.run_id,
        task_type=run.task_type,
        status=run.status,
        graph_version=run.graph_version,
        as_of=run.as_of,
        started_at=run.started_at,
        updated_at=run.updated_at,
        ended_at=run.ended_at,
        budget=dict(run.budget),
        totals={
            "steps": len(steps),
            "tokens_in": sum(s.tokens_in for s in steps),
            "tokens_out": sum(s.tokens_out for s in steps),
            "latency_ms": sum(s.latency_ms for s in steps),
        },
        steps=[
            StepOut(
                step_id=s.step_id,
                node=s.node,
                mode=s.mode,
                kind=s.kind,
                tool=s.tool_name,
                model=s.model,
                prompt_version=s.prompt_version,
                tokens_in=s.tokens_in,
                tokens_out=s.tokens_out,
                latency_ms=s.latency_ms,
                outcome=s.outcome,
                item_id=s.item_id,
                created_at=s.created_at,
            )
            for s in steps
        ],
        summary=summary,
    )


def _sse(event: Mapping[str, object]) -> str:
    kind: str = str(event.get("type", "message"))
    return f"event: {kind}\ndata: {json.dumps(event, sort_keys=True, default=str)}\n\n"


@router.get("/{run_id}/events")
async def run_events(run_id: str, principal: Viewer, runner: RunnerDep) -> StreamingResponse:
    """Server-sent events: node progress, approvals and statuses until the run pauses or ends."""
    try:
        view = await runner.view(principal, run_id)
    except RunNotFound:
        raise NotFound() from None

    async def stream() -> AsyncIterator[str]:
        if not runner.events.has_history(run_id):
            # e.g. after a restart: report the stored status and stop.
            yield _sse({"type": "status", "status": view.run.status, "seq": 0})
            return
        async for event in runner.events.subscribe(run_id):
            yield _sse(event)

    media: Literal["text/event-stream"] = "text/event-stream"
    return StreamingResponse(stream(), media_type=media, headers={"Cache-Control": "no-cache"})
