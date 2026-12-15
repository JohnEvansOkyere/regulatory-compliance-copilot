"""Reporting Agent (workflow, AGENTIC_DESIGN §4).

Builds the report from **approved** state only: accepted or edited findings, approved tasks. The
body is templated. The executive summary is one validated LLM call, and each of its sentences must
reference known finding, citation or change IDs and pass the decision-language guard (INV-01).
Sentences that don't are dropped, counted, and the report is flagged for human review.

The launcher seeds a `report` run with the approved state of its source run.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import TERMINAL_STATUSES, NodeKit, Update
from financial_docs_copilot.agents.state import CaseState, ReportRequest
from financial_docs_copilot.agents.tools.schemas import RenderReportResult
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.reports import ReportDraft, ReportSection, ReportSentence
from financial_docs_copilot.services.decision_language import decision_language_violations

AGENT = "reporting"


class SummarySentence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1000)
    finding_ids: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    change_ids: list[str] = Field(default_factory=list)


class ExecutiveSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sentences: list[SummarySentence]


def _body(state: CaseState, kind: Literal["gap", "change"]) -> list[ReportSentence]:
    if kind == "gap":
        return [
            ReportSentence(
                text=(
                    f"Obligation {f.obligation_id}: suggested coverage '{f.coverage}', "
                    f"suggested risk '{f.suggested_risk or 'not assessed'}' ({f.review_status})."
                ),
                finding_ids=[f.finding_id],
            )
            for f in state.findings
            if f.review_status in ("accepted", "edited")
        ]
    return [
        ReportSentence(
            text=f"Suggested task '{t.title}' for change {t.source_id} (approved by a reviewer).",
            change_ids=[t.source_id],
        )
        for t in state.draft_tasks
        if t.status == "approved"
    ]


async def reporting(state: CaseState, deps: AgentDeps) -> Update:
    if not isinstance(state.request, ReportRequest):
        return {}
    request = state.request
    kit = NodeKit.for_state(deps, AGENT, state)
    # Every sentence is guarded, body included: approved task titles are model-drafted (INV-01).
    drafted = _body(state, request.report_kind)
    body = [s for s in drafted if not decision_language_violations(s.text)]
    body_violations = len(drafted) - len(body)
    if not body:
        kit.errors.append(
            SafeError(
                code="nothing_approved",
                message="There is no approved content to report on.",
                node=AGENT,
            )
        )
        return kit.finish(status="abstained")

    known = {
        "finding_ids": {i for s in body for i in s.finding_ids},
        "change_ids": {i for s in body for i in s.change_ids},
        # Only evidence the citation verifier confirmed can be cited (INV-08).
        "citation_ids": {e.evidence_id for e in state.evidence if e.verification == "verified"},
    }
    outcome = await kit.structured(
        ExecutiveSummary,
        "reporting/executive_summary",
        {
            "report_kind": request.report_kind,
            "sentences": [s.model_dump(mode="json") for s in body],
        },
    )
    if outcome.budget_exceeded:
        return kit.finish(status="escalated")

    summary: list[ReportSentence] = []
    violations = body_violations
    needs_review = outcome.value is None
    for sentence in outcome.value.sentences if outcome.value else []:
        refs_known = all(set(getattr(sentence, field)) <= ids for field, ids in known.items())
        if decision_language_violations(sentence.text):
            violations += 1
            continue
        if not refs_known or not (
            sentence.finding_ids or sentence.citation_ids or sentence.change_ids
        ):
            needs_review = True
            continue
        summary.append(ReportSentence.model_validate(sentence.model_dump()))

    report = ReportDraft(
        report_id=f"report-{state.run_id}",
        kind=request.report_kind,
        source_id=request.source_run_id,
        sections=[
            ReportSection(heading="Executive summary", sentences=summary),
            ReportSection(
                heading="Findings" if request.report_kind == "gap" else "Changes", sentences=body
            ),
        ],
        decision_language_violations=violations,
        needs_human_review=needs_review or violations > 0,
    )
    await kit.tool("render_report", {"report_id": report.report_id}, RenderReportResult)
    status = "escalated" if kit.out_of_budget() else state.status
    return kit.finish(report=report, status=status)


def route_after_reporting(state: CaseState) -> Literal["approve_publication", "supervisor"]:
    if state.status in TERMINAL_STATUSES or state.report is None:
        return "supervisor"
    return "approve_publication"
