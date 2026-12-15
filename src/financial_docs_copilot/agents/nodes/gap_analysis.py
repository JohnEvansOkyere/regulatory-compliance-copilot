"""Gap Analysis Agent (workflow, fanned out per obligation with `Send`; AGENTIC_DESIGN §4).

Each branch gets one obligation plus the run context it needs (`GapBranch`), and returns exactly
one finding for it. Coverage comes from a validated LLM call. Numeric thresholds are compared by a
tool, and deterministic rules reconcile coverage and suggest a risk (INV-06, INV-09). A branch that
fails validation or runs out of budget still returns a finding, marked `unclear` and
`needs_human_review`: failures are isolated per obligation.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from langgraph.types import Send
from pydantic import BaseModel, ConfigDict

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import TERMINAL_STATUSES, NodeKit, Update
from financial_docs_copilot.agents.state import BudgetUsage, CaseState, GapAnalysisRequest
from financial_docs_copilot.agents.tools.context import ToolContext
from financial_docs_copilot.agents.tools.schemas import (
    CompareThresholdsResult,
    SearchPolicyResult,
)
from financial_docs_copilot.domain.access import Principal
from financial_docs_copilot.domain.findings import Coverage, GapFinding
from financial_docs_copilot.domain.obligations import ObligationRef
from financial_docs_copilot.domain.risk import (
    ThresholdResult,
    reconcile_coverage,
    suggest_risk,
)

AGENT = "gap_analysis"
SNIPPETS = 3
NEEDS_REVIEW_RATIONALE = (
    "The automated assessment could not be completed; a reviewer must assess this obligation."
)


class GapBranch(BaseModel):
    """The input of one fanned-out branch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    obligation: ObligationRef
    policy_id: str
    candidate_segment_ids: list[str]
    tenant_id: str
    principal: Principal
    as_of: date
    run_id: str
    budget_used: BudgetUsage


class CoverageAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    coverage: Coverage
    rationale: str
    policy_segment_ids: list[str]
    suggested_action: str | None = None


def fan_out(state: CaseState) -> list[Send] | Literal["review_findings", "supervisor"]:
    """One `Send` per in-scope obligation, or straight on when there is nothing to assess."""
    if state.status in TERMINAL_STATUSES or not isinstance(state.request, GapAnalysisRequest):
        return "supervisor"
    if not state.obligations:
        return "review_findings"
    return [
        Send(
            AGENT,
            GapBranch(
                obligation=obligation,
                policy_id=state.request.policy_id,
                candidate_segment_ids=[
                    s.segment_id
                    for s in state.policy_segments
                    if obligation.obligation_id in s.candidate_for_obligation_ids
                ],
                tenant_id=state.tenant_id,
                principal=state.principal,
                as_of=state.as_of,
                run_id=str(state.run_id),
                budget_used=state.budget,
            ),
        )
        for obligation in state.obligations
    ]


def _needs_review(obligation: ObligationRef, segment_ids: list[str]) -> GapFinding:
    return GapFinding(
        finding_id=f"finding-{obligation.obligation_id}",
        obligation_id=obligation.obligation_id,
        coverage="unclear",
        policy_segment_ids=segment_ids,
        rationale=NEEDS_REVIEW_RATIONALE,
        suggested_risk=None,
        needs_human_review=True,
    )


async def gap_analysis(branch: GapBranch, deps: AgentDeps) -> Update:
    obligation = branch.obligation
    ctx = ToolContext(
        tenant_id=branch.tenant_id,
        principal=branch.principal,
        as_of=branch.as_of,
        run_id=branch.run_id,
    )
    kit = NodeKit.start(deps, AGENT, ctx, branch.budget_used, item_id=obligation.obligation_id)

    def done(finding: GapFinding) -> Update:
        return kit.finish(findings=[finding])

    found = await kit.tool(
        "search_policy",
        {"query": obligation.action, "policy_id": branch.policy_id, "top_k": SNIPPETS},
        SearchPolicyResult,
    )
    hits = found.hits if found else []
    known_ids = {hit.segment.segment_id for hit in hits} | set(branch.candidate_segment_ids)

    thresholds: list[ThresholdResult] = []
    for segment_id in sorted(known_ids):
        compared = await kit.tool(
            "compare_thresholds",
            {"obligation_id": obligation.obligation_id, "segment_id": segment_id},
            CompareThresholdsResult,
        )
        if compared is not None:
            thresholds.extend(c.result for c in compared.comparisons)
    if kit.out_of_budget():
        return done(_needs_review(obligation, sorted(known_ids)))

    outcome = await kit.structured(
        CoverageAssessment,
        "gap_analysis/assess_coverage",
        {
            "obligation_id": obligation.obligation_id,
            "obligation": {
                "actor": obligation.actor,
                "modality": obligation.modality,
                "action": obligation.action,
            },
            "policy_snippets": [
                {"segment_id": hit.segment.segment_id, "snippet": hit.snippet} for hit in hits
            ],
            "thresholds": list(thresholds),
        },
    )
    if outcome.value is None:
        return done(_needs_review(obligation, sorted(known_ids)))

    assessment = outcome.value
    cited = [s for s in assessment.policy_segment_ids if s in known_ids]
    invented = len(cited) != len(assessment.policy_segment_ids)  # INV-04
    claimed = assessment.coverage
    unsupported = claimed in ("covered", "partial") and not cited
    if unsupported:
        claimed = "unclear"  # a coverage claim needs at least one real policy segment
    decision = reconcile_coverage(claimed, thresholds)
    risk = suggest_risk(decision.coverage, obligation.modality, thresholds)
    rationale = assessment.rationale
    if decision.basis:
        rationale = f"{rationale} {decision.basis}"
    return done(
        GapFinding(
            finding_id=f"finding-{obligation.obligation_id}",
            obligation_id=obligation.obligation_id,
            coverage=decision.coverage,
            policy_segment_ids=cited,
            # Provenance comes from the obligation itself (obligation_id -> its provenance).
            # Gap runs gather no provision evidence in M1, so no evidence IDs are claimed here.
            evidence_ids=[],
            rationale=rationale,
            suggested_risk=risk.risk,
            risk_basis=risk.basis,
            suggested_action=assessment.suggested_action,
            needs_human_review=invented or unsupported or decision.overridden,
        )
    )
