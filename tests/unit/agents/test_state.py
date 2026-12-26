"""CaseState shape and reducers (AGENTIC_DESIGN §3)."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from financial_docs_copilot.agents.state import (
    AGENT_NAMES,
    GRAPH_VERSION,
    IMMUTABLE_FIELDS,
    AgentUsage,
    BudgetUsage,
    CaseState,
    GapAnalysisRequest,
    QARequest,
    add_usage,
    append_errors,
)
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.findings import GapFinding

PRINCIPAL = Principal(tenant_id="tenant-a", user_id="u1", role=Role.ANALYST)

DESIGN_FIELDS = {
    "run_id", "tenant_id", "principal", "task_type", "request", "as_of", "plan", "conversation",
    "evidence", "obligations", "policy_segments", "findings", "changes", "draft_tasks", "answer",
    "report", "approvals", "budget", "status", "errors",
    "sub_questions",  # M4 (ADR-025)
}  # fmt: skip


def _state(**overrides: Any) -> CaseState:
    values: dict[str, Any] = {
        "run_id": UUID(int=1),
        "tenant_id": "tenant-a",
        "principal": PRINCIPAL,
        "task_type": "gap_analysis",
        "request": GapAnalysisRequest(policy_id="pol-a-aml"),
        "as_of": date(2026, 6, 30),
    }
    values.update(overrides)
    return CaseState(**values)


def test_fields_match_agentic_design_exactly() -> None:
    assert set(CaseState.model_fields) == DESIGN_FIELDS
    assert IMMUTABLE_FIELDS <= DESIGN_FIELDS
    assert GRAPH_VERSION


def test_agent_names() -> None:
    assert set(AGENT_NAMES) == {
        "supervisor", "research", "policy_analysis", "gap_analysis", "monitoring", "reporting",
        "citation_verifier",
    }  # fmt: skip


def test_defaults() -> None:
    state = _state()
    assert state.status == "running"
    assert state.findings == []
    assert state.budget.total == AgentUsage()


def test_request_kind_must_match_task_type() -> None:
    with pytest.raises(ValidationError, match="request kind"):
        _state(task_type="qa")


def test_principal_must_belong_to_tenant() -> None:
    other = Principal(tenant_id="tenant-b", user_id="u2", role=Role.ANALYST)
    with pytest.raises(ValidationError, match="principal"):
        _state(principal=other)


def test_request_is_discriminated() -> None:
    state = _state(task_type="qa", request={"kind": "qa", "question": "What must be kept?"})
    assert isinstance(state.request, QARequest)


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError):
        _state(confidence=0.99)


def _finding(finding_id: str, coverage: str = "missing") -> GapFinding:
    return GapFinding.model_validate(
        {"finding_id": finding_id, "obligation_id": "o", "coverage": coverage, "rationale": "r"}
    )


def test_findings_reducer_upserts_by_id() -> None:
    reducer = CaseState.model_fields["findings"].metadata[0]
    merged = reducer([_finding("f1"), _finding("f2")], [_finding("f1", "covered"), _finding("f3")])
    assert [(f.finding_id, f.coverage) for f in merged] == [
        ("f1", "covered"),
        ("f2", "missing"),
        ("f3", "missing"),
    ]


def test_errors_reducer_appends() -> None:
    a = SafeError(code="a", message="a")
    b = SafeError(code="b", message="b")
    assert append_errors([a], [b]) == [a, b]


def test_budget_reducer_adds_deltas() -> None:
    total = BudgetUsage(per_agent={"research": AgentUsage(steps=2, tokens_in=10)})
    delta = BudgetUsage(
        per_agent={"research": AgentUsage(steps=1), "gap_analysis": AgentUsage(steps=4)}
    )
    merged = add_usage(total, delta)
    assert merged.for_agent("research") == AgentUsage(steps=3, tokens_in=10)
    assert merged.total.steps == 7
