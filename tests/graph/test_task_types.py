"""M1-AT1 / AT2 / AT3: every task type runs end to end on the real graph with the mock LLM."""

from __future__ import annotations

import pytest

from financial_docs_copilot.agents.state import (
    ChangeAnalysisRequest,
    GapAnalysisRequest,
    QARequest,
    ReportRequest,
)
from financial_docs_copilot.domain.findings import GapFinding
from graph.harness import INTERRUPTED, OFFICER, decision, initial_state, make_harness
from graph.scripts import change_script, gap_script, qa_script, report_script
from unit.agents.support import AML_V1, AML_V2, EV_S13

pytestmark = [pytest.mark.anyio, pytest.mark.graph]

GAP_REQUEST = GapAnalysisRequest(policy_id="pol-a-aml")


# ---------------------------------------------------------------- qa


async def test_m1_at1_qa_runs_to_completion_with_verified_citations() -> None:
    h = make_harness(qa_script())
    trajectory = await h.start(
        initial_state(QARequest(question="How long must customer records be kept?"))
    )
    assert trajectory == ["supervisor", "research", "citation_verifier", "supervisor"]
    state = await h.state()
    assert state.status == "completed"
    assert state.answer is not None
    # The verifier dropped c2: its quote isn't in the provision (INV-08).
    assert [c.claim_id for c in state.answer.claims] == ["c1"]
    (evidence,) = state.evidence
    assert evidence.verification == "verified"
    assert evidence.provenance.provision_path == "Part II > s.13"
    assert evidence.provenance.version_id == AML_V2
    assert [t.role for t in state.conversation] == ["user", "assistant"]
    assert [s.status for s in state.plan] == ["done", "done"]


async def test_qa_with_no_verifiable_claim_abstains() -> None:
    from financial_docs_copilot.adapters.llm.scripted_mock import ScriptedResponse, ScriptEntry
    from graph.scripts import RESEARCH_LOOP

    bad = ScriptedResponse(
        output={
            "claims": [
                {
                    "claim_id": "c1",
                    "statement": "Invented.",
                    "citations": [{"evidence_id": EV_S13, "quote": "ten years"}],
                }
            ]
        }
    )
    h = make_harness([ScriptEntry(task="research", responses=[RESEARCH_LOOP, bad])])
    await h.start(initial_state(QARequest(question="How long?")))
    state = await h.state()
    assert state.status == "abstained"
    assert state.answer is not None
    assert state.answer.abstention_reason == "no_verifiable_citations"


# ---------------------------------------------------------------- gap analysis


async def test_m1_at2_gap_fans_out_one_branch_per_obligation_and_reduces() -> None:
    h = make_harness(gap_script())
    trajectory = await h.start(initial_state(GAP_REQUEST))
    assert trajectory == [
        "supervisor",
        "research",
        "citation_verifier",
        "supervisor",
        "policy_analysis",
        "gap_analysis",
        "gap_analysis",
        "gap_analysis",
        "review_findings",
        INTERRUPTED,
    ]
    state = await h.state()
    findings: dict[str, GapFinding] = {f.obligation_id: f for f in state.findings}
    assert set(findings) == {"obl-cdd-verify", "obl-records-6y", "obl-str-24h"}
    assert findings["obl-cdd-verify"].coverage == "covered"
    assert findings["obl-cdd-verify"].suggested_risk == "low"
    # The model said "covered", but retention is 5 < 6 years: code wins (INV-06).
    records = findings["obl-records-6y"]
    assert (records.coverage, records.suggested_risk) == ("partial", "medium")
    assert records.needs_human_review is True
    assert "weaker" in records.rationale
    assert findings["obl-str-24h"].suggested_risk == "high"
    assert all(f.review_status == "suggested" for f in state.findings)  # INV-01
    assert all(f.risk_basis for f in state.findings)  # INV-09
    # Three branches, each with its own per-item usage, merged into one total.
    assert state.budget.for_agent("gap_analysis").steps > 3


async def test_m1_at3_gap_pauses_awaiting_human_then_officer_approval_completes() -> None:
    h = make_harness(gap_script())
    await h.start(initial_state(GAP_REQUEST))
    state = await h.state()
    assert state.status == "awaiting_human"
    assert await h.next_nodes() == ("review_findings",)
    (payload,) = await h.pending()
    assert payload["interrupt"] == "review_findings"
    assert payload["required_role"] == "compliance_officer"
    assert sorted(payload["item_ids"]) == [
        "finding-obl-cdd-verify",
        "finding-obl-records-6y",
        "finding-obl-str-24h",
    ]
    assert payload["items_needing_review"] == ["finding-obl-records-6y"]

    trajectory = await h.resume(decision("review_findings"))
    assert trajectory == ["review_findings", "supervisor"]
    state = await h.state()
    assert state.status == "completed"
    assert {f.review_status for f in state.findings} == {"accepted"}
    assert {f.reviewer_id for f in state.findings} == {OFFICER.user_id}
    (approval,) = state.approvals
    assert (approval.decision, approval.approver_role) == ("approve", "compliance_officer")
    (audit,) = [e for e in h.recorder.audit_events if e.event_type == "approval.decided"]
    assert audit.actor_id == OFFICER.user_id


# ---------------------------------------------------------------- change analysis


async def test_m1_at1_change_analysis_drafts_tasks_and_waits_for_approval() -> None:
    h = make_harness(change_script())
    request = ChangeAnalysisRequest(from_version_id=AML_V1, to_version_id=AML_V2)
    trajectory = await h.start(initial_state(request))
    assert trajectory == ["supervisor", "monitoring", "approve_tasks", INTERRUPTED]
    state = await h.state()
    (change,) = state.changes
    assert (change.change_id, change.change_type) == ("chg-records", "tightened")
    assert change.affected_policy_segment_ids
    (task,) = state.draft_tasks  # the task pointing at an invented change was dropped
    assert (task.source_id, task.status) == ("chg-records", "draft")
    assert "unknown_source_dropped" in {e.code for e in state.errors}

    trajectory = await h.resume(decision("approve_tasks"))
    assert trajectory == ["approve_tasks", "supervisor"]
    state = await h.state()
    assert state.status == "completed"
    assert [t.status for t in state.draft_tasks] == ["approved"]


# ---------------------------------------------------------------- report


def _approved_findings() -> list[GapFinding]:
    return [
        GapFinding(
            finding_id="finding-obl-records-6y",
            obligation_id="obl-records-6y",
            coverage="partial",
            rationale="Retention shorter than required.",
            suggested_risk="medium",
            risk_basis="Rule matrix: coverage is partial.",
            review_status="accepted",
        ),
        GapFinding(
            finding_id="finding-obl-str-24h",
            obligation_id="obl-str-24h",
            coverage="missing",
            rationale="Not covered.",
            review_status="rejected",
        ),
    ]


async def test_m1_at1_report_uses_approved_state_and_guards_decision_language() -> None:
    h = make_harness(report_script())
    request = ReportRequest(report_kind="gap", source_run_id="run-source")
    trajectory = await h.start(initial_state(request, findings=_approved_findings()))
    assert trajectory == ["supervisor", "reporting", "approve_publication", INTERRUPTED]
    state = await h.state()
    report = state.report
    assert report is not None
    summary, body = report.sections
    assert [s.finding_ids for s in body.sentences] == [
        ["finding-obl-records-6y"]
    ]  # rejected one left out
    assert [s.text for s in summary.sentences] == ["One obligation shows a suggested partial gap."]
    assert report.decision_language_violations == 1
    assert report.needs_human_review is True
    assert report.status == "draft"

    await h.resume(decision("approve_publication"))
    state = await h.state()
    assert state.status == "completed"
    assert state.report is not None
    assert state.report.status == "approved"


async def test_report_with_nothing_approved_abstains_without_llm_call() -> None:
    h = make_harness([])
    request = ReportRequest(report_kind="change", source_run_id="run-source")
    trajectory = await h.start(initial_state(request))
    assert trajectory == ["supervisor", "reporting", "supervisor"]
    state = await h.state()
    assert state.status == "abstained"
    assert "nothing_approved" in {e.code for e in state.errors}
    assert h.llm.calls == []
