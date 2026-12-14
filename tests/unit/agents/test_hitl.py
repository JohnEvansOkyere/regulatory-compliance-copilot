"""HITL resume checks and payloads, including `review_obligations` (wired into the graph in M5)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

import pytest

from financial_docs_copilot.agents.hitl import (
    ResumeDecision,
    approval_id_for,
    build_payload,
    check_resume,
)
from financial_docs_copilot.agents.state import CaseState, QARequest
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.domain.obligations import ObligationRef
from unit.agents.support import FIXTURES_ROOT

ANALYST = Principal(tenant_id="tenant-a", user_id="analyst", role=Role.ANALYST)
OFFICER = Principal(tenant_id="tenant-a", user_id="officer", role=Role.COMPLIANCE_OFFICER)
RUN = UUID(int=7)


def _state() -> CaseState:
    import json

    raw = json.loads((FIXTURES_ROOT / "public" / "obligations.json").read_text(encoding="utf-8"))
    obligations = [ObligationRef.model_validate({**o, "status": "suggested"}) for o in raw]
    return CaseState(
        run_id=RUN,
        tenant_id="tenant-a",
        principal=ANALYST,
        task_type="qa",
        request=QARequest(question="q"),
        as_of=date(2026, 6, 30),
        obligations=obligations,
    )


def _decision(
    verdict: str = "approve", approver: Principal = OFFICER, **kw: object
) -> ResumeDecision:
    return ResumeDecision.model_validate(
        {
            "approval_id": approval_id_for(RUN, "review_obligations"),
            "decision": verdict,
            "approver": approver,
            **kw,
        }
    )


def test_review_obligations_payload_lists_suggested_obligations_only_by_id() -> None:
    payload = build_payload(_state(), "review_obligations")
    assert payload.item_ids == ["obl-cdd-verify", "obl-records-6y", "obl-str-24h"]
    assert payload.required_role == Role.COMPLIANCE_OFFICER
    assert "shall" not in payload.model_dump_json()  # IDs, not obligation text


@pytest.mark.parametrize(
    ("decision", "refusal"),
    [
        (_decision(approver=ANALYST), "insufficient_role"),
        (_decision(approval_id="review_findings:x"), "wrong_approval"),
        (_decision("reject"), "reason_required"),
        (
            _decision(
                "edit",
                reason="r",
                edits=[{"item_id": "obl-str-24h", "field": "actor", "value": "x"}],
            ),
            "decision_not_supported",
        ),
        (
            _decision(edits=[{"item_id": "obl-str-24h", "field": "actor", "value": "x"}]),
            "invalid_edit",
        ),
    ],
)
def test_refusals(decision: ResumeDecision, refusal: str) -> None:
    assert (
        check_resume(_state(), "review_obligations", decision, segregation_of_duties=True)
        == refusal
    )


def test_valid_decision_passes() -> None:
    assert (
        check_resume(_state(), "review_obligations", _decision(), segregation_of_duties=True)
        is None
    )


def test_unknown_resume_fields_rejected() -> None:
    with pytest.raises(ValueError, match="extra"):
        _decision(confidence=1.0)
