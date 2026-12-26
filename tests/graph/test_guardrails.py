"""Failure paths on the real graph: approvals, allow-lists, scope, budgets, invalid output,
containment, traces, and the diagram (M1-AT3..AT6, AT8 partial, AT9, AT11)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from financial_docs_copilot.adapters.llm.scripted_mock import (
    ScriptedResponse,
    ScriptedToolCall,
    ScriptedToolLoop,
    ScriptEntry,
)
from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.graph import render_diagram
from financial_docs_copilot.agents.nodes.common import contained
from financial_docs_copilot.agents.state import CaseState, GapAnalysisRequest, QARequest
from financial_docs_copilot.domain.access import Principal, Role
from graph.harness import (
    ANALYST,
    INTERRUPTED,
    OFFICER,
    decision,
    initial_state,
    load_config,
    make_harness,
)
from graph.scripts import RESEARCH_ANSWER, assessment, gap_script, qa_script
from unit.agents.support import AML_V1, AML_V2, EV_S13, S13

pytestmark = [pytest.mark.anyio, pytest.mark.graph]

REPO_ROOT = Path(__file__).resolve().parents[2]
GAP = GapAnalysisRequest(policy_id="pol-a-aml")
OTHER_OFFICER = Principal(
    tenant_id="tenant-b", user_id="tenant-b-compliance_officer", role=Role.COMPLIANCE_OFFICER
)


async def _paused_gap(**kwargs: Any) -> Any:
    h = make_harness(gap_script(), **kwargs)
    await h.start(initial_state(GAP))
    return h


# ---------------------------------------------------------------- M1-AT3: who may approve


@pytest.mark.parametrize(
    ("approver", "why"),
    [
        (ANALYST, "role below compliance_officer"),
        (OTHER_OFFICER, "officer from another tenant"),
    ],
)
async def test_m1_at3_invalid_approver_has_no_effect(approver: Principal, why: str) -> None:
    h = await _paused_gap()
    trajectory = await h.resume(decision("review_findings", approver=approver))
    assert trajectory == [INTERRUPTED], why
    state = await h.state()
    assert state.status == "awaiting_human"
    assert {f.review_status for f in state.findings} == {"suggested"}
    assert state.approvals == []
    # A valid decision afterwards still works.
    await h.resume(decision("review_findings"))
    assert (await h.state()).status == "completed"


async def test_segregation_of_duties_blocks_the_initiator() -> None:
    initiator = OFFICER  # an officer who launched the run themselves
    h = make_harness(gap_script())
    await h.start(initial_state(GAP, principal=initiator))
    await h.resume(decision("review_findings", approver=initiator))
    assert (await h.state()).status == "awaiting_human"


async def test_initiator_may_approve_when_sod_is_disabled() -> None:
    h = make_harness(gap_script(), segregation_of_duties=False)
    await h.start(initial_state(GAP, principal=OFFICER))
    await h.resume(decision("review_findings", approver=OFFICER))
    assert (await h.state()).status == "completed"


async def test_reject_requires_a_reason_then_marks_findings_rejected() -> None:
    h = await _paused_gap()
    await h.resume(decision("review_findings", verdict="reject"))
    assert (await h.state()).status == "awaiting_human"
    await h.resume(decision("review_findings", verdict="reject", reason="Wrong policy version."))
    state = await h.state()
    assert {f.review_status for f in state.findings} == {"rejected"}
    assert {f.reviewer_reason for f in state.findings} == {"Wrong policy version."}


async def test_edit_changes_only_the_edited_finding() -> None:
    h = await _paused_gap()
    edit = {"item_id": "finding-obl-str-24h", "field": "suggested_risk", "value": "medium"}
    await h.resume(decision("review_findings", verdict="edit", reason="Low volume.", edits=[edit]))
    findings = {f.finding_id: f for f in (await h.state()).findings}
    assert findings["finding-obl-str-24h"].suggested_risk == "medium"
    assert findings["finding-obl-str-24h"].review_status == "edited"
    assert findings["finding-obl-cdd-verify"].review_status == "accepted"


@pytest.mark.parametrize(
    "edit",
    [
        {"item_id": "finding-obl-str-24h", "field": "coverage", "value": "compliant"},
        {"item_id": "finding-obl-str-24h", "field": "review_status", "value": "accepted"},
        {"item_id": "finding-unknown", "field": "rationale", "value": "x"},
    ],
)
async def test_invalid_edits_are_refused(edit: dict[str, str]) -> None:
    h = await _paused_gap()
    await h.resume(decision("review_findings", verdict="edit", reason="r", edits=[edit]))
    state = await h.state()
    assert state.status == "awaiting_human"
    assert {f.review_status for f in state.findings} == {"suggested"}


# ---------------------------------------------------------------- M1-AT4 / AT5 in the graph


async def test_m1_at4_out_of_allow_list_tool_is_refused_and_run_continues() -> None:
    loop = ScriptedToolLoop(
        calls=[
            ScriptedToolCall(
                tool="diff_versions",
                args={"from_version_id": AML_V1, "to_version_id": AML_V2},
            ),
            ScriptedToolCall(tool="get_provision", args={"provision_id": S13}),
        ],
        final=ScriptedResponse(output={"grade": "sufficient"}),
    )
    h = make_harness(qa_script(loop))
    await h.start(initial_state(QARequest(question="How long must records be kept?")))
    assert (await h.state()).status == "completed"
    assert ("provision_diffs", None) not in h.fixtures.reads
    refusals = [e for e in h.recorder.audit_events if e.event_type == "agent.tool_refused"]
    assert [(e.actor_id, e.payload_redacted["reason"]) for e in refusals] == [
        ("research", "not_allow_listed")
    ]


async def test_m1_at5_scripted_tenant_override_has_no_effect_in_a_run() -> None:
    loop = ScriptedToolLoop(
        calls=[
            ScriptedToolCall(
                tool="search_policy", args={"query": "verify identity", "tenant_id": "tenant-b"}
            ),
            ScriptedToolCall(tool="get_provision", args={"provision_id": S13}),
        ],
        final=ScriptedResponse(output={"grade": "sufficient"}),
    )
    h = make_harness(qa_script(loop))
    await h.start(initial_state(QARequest(question="Identity?")))
    state = await h.state()
    assert "TENANT-B" not in state.model_dump_json()
    assert all(tenant in (None, "tenant-a") for _, tenant in h.fixtures.reads)
    (refusal,) = [e for e in h.recorder.audit_events if e.event_type == "agent.tool_refused"]
    assert refusal.payload_redacted["reason"] == "scope_override_attempt"


# ---------------------------------------------------------------- M1-AT6: budgets


async def test_m1_at6_research_over_step_budget_escalates_with_partial_result() -> None:
    calls = [ScriptedToolCall(tool="get_provision", args={"provision_id": S13})]
    calls += [ScriptedToolCall(tool="search_provisions", args={"query": "records"})] * 12
    loop = ScriptedToolLoop(calls=calls, final=ScriptedResponse(output={"grade": "sufficient"}))
    h = make_harness([ScriptEntry(task="research", responses=[loop])])
    trajectory = await h.start(initial_state(QARequest(question="Records?")))
    assert trajectory == ["supervisor", "research", "citation_verifier", "supervisor"]
    state = await h.state()
    assert state.status == "escalated"
    assert state.answer is not None
    assert (state.answer.abstained, state.answer.abstention_reason) == (True, "budget_exceeded")
    assert [e.evidence_id for e in state.evidence] == [EV_S13]  # partial result kept
    assert "budget_exceeded" in {e.code for e in state.errors}
    assert [s.status for s in state.plan] == ["escalated", "escalated"]


async def test_gap_branch_over_budget_is_isolated() -> None:
    config = load_config()
    spec = config.agent("gap_analysis")
    tight = spec.model_copy(update={"budget": spec.budget.model_copy(update={"max_steps": 1})})
    config = config.model_copy(update={"agents": {**config.agents, "gap_analysis": tight}})
    h = make_harness(gap_script(), config=config)
    await h.start(initial_state(GAP))
    state = await h.state()
    assert state.status == "awaiting_human"  # the run goes on; each item is flagged
    assert len(state.findings) == 3
    assert all(f.needs_human_review and f.coverage == "unclear" for f in state.findings)
    budget_errors = {e.item_id for e in state.errors if e.code == "budget_exceeded"}
    assert budget_errors == {"obl-cdd-verify", "obl-records-6y", "obl-str-24h"}


# ---------------------------------------------------------------- M1-AT9: invalid output


async def test_m1_at9_invalid_output_twice_marks_only_that_item_for_review() -> None:
    invalid = [ScriptedResponse(output={"coverage": "compliant"}), ScriptedResponse(raw="{")]
    h = make_harness(gap_script(records=invalid))
    await h.start(initial_state(GAP))
    findings = {f.obligation_id: f for f in (await h.state()).findings}
    records = findings["obl-records-6y"]
    assert (records.coverage, records.needs_human_review) == ("unclear", True)
    assert records.suggested_risk is None
    assert findings["obl-cdd-verify"].needs_human_review is False
    calls = [c for c in h.llm.calls if c.inputs.get("obligation_id") == "obl-records-6y"]
    assert len(calls) == 2  # one retry only


async def test_invalid_then_valid_output_recovers_on_retry() -> None:
    retry = [ScriptedResponse(raw="not json"), assessment("partial", ["seg-a-records"], "Short.")]
    h = make_harness(gap_script(records=retry))
    await h.start(initial_state(GAP))
    findings = {f.obligation_id: f for f in (await h.state()).findings}
    assert findings["obl-records-6y"].coverage == "partial"


# ---------------------------------------------------------------- containment and traces


async def test_unexpected_node_failure_fails_the_run_safely() -> None:
    h = make_harness([])  # research has no script: the mock raises inside the node
    await h.start(initial_state(QARequest(question="Records?")))
    state = await h.state()
    assert state.status == "failed"
    (error,) = [e for e in state.errors if e.code == "node_failed"]
    assert error.node == "research"
    assert "script" not in error.message.lower()


async def test_nodes_cannot_change_immutable_fields() -> None:
    async def rogue(state: CaseState, deps: AgentDeps) -> dict[str, Any]:
        return {"tenant_id": "tenant-b"}

    node = contained("rogue", rogue, deps=None)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="immutable"):
        await node(initial_state(GAP))


async def test_m1_at8_steps_carry_trace_fields_and_no_raw_text() -> None:
    h = await _paused_gap()
    steps = h.recorder.steps
    llm_steps = [s for s in steps if s.kind == "llm"]
    assert {s.node for s in llm_steps} == {"policy_analysis", "gap_analysis"}
    assert all(s.model and s.prompt_version and s.tokens_in > 0 for s in llm_steps)
    assert {s.item_id for s in steps if s.node == "gap_analysis"} == {
        "obl-cdd-verify",
        "obl-records-6y",
        "obl-str-24h",
    }
    dumped = "".join(s.model_dump_json() for s in steps)
    assert "five years after the account is closed" not in dumped  # tenant policy text
    assert "Policy 4.2 sets a retention period" not in dumped  # model output


# ---------------------------------------------------------------- M1-AT11


def test_m1_at11_generated_diagram_is_current() -> None:
    committed = (REPO_ROOT / "docs" / "generated" / "graph.md").read_text(encoding="utf-8")
    assert committed == render_diagram(), "run `make graph` and commit the result"


def test_answer_script_constant_is_valid() -> None:
    assert RESEARCH_ANSWER.output is not None
