"""M4 answer-contract fields on `AnswerDraft` (RAG_DESIGN §4, ADR-022)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from financial_docs_copilot.domain.evidence import AnswerDraft, ConflictNote


def test_an_answer_saved_before_m4_still_loads() -> None:
    old = {
        "claims": [
            {
                "claim_id": "c1",
                "statement": "s",
                "citations": [{"evidence_id": "ev", "quote": "a quote here"}],
            }
        ],
        "abstained": False,
        "abstention_reason": None,
        "needs_human_review": False,
    }
    answer = AnswerDraft.model_validate(old)
    assert answer.status == "answered"
    assert answer.claims[0].kind == "interpretation"
    assert answer.conflicts == [] and answer.limitations == [] and answer.short_answer is None


def test_status_is_derived_and_not_stored() -> None:
    note = ConflictNote(claim_ids=["a", "b"], instrument_ids=["x", "y"], reason="r", source="rule")
    assert AnswerDraft(conflicts=[note]).status == "conflict"
    assert AnswerDraft(abstained=True, conflicts=[note]).status == "abstained"
    assert "status" not in AnswerDraft().model_dump()
    with pytest.raises(ValidationError):
        AnswerDraft.model_validate({"status": "answered"})  # extra="forbid"


def test_a_conflict_needs_two_claims_and_two_instruments() -> None:
    with pytest.raises(ValidationError):
        ConflictNote(claim_ids=["a"], instrument_ids=["x", "y"], reason="r", source="rule")
    with pytest.raises(ValidationError):
        ConflictNote(claim_ids=["a", "b"], instrument_ids=["x"], reason="r", source="model")
