"""Domain models: strict, immutable, invariant-carrying (INV-05, INV-07, INV-09)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.evidence import Claim
from financial_docs_copilot.domain.findings import GapFinding
from financial_docs_copilot.domain.provenance import Provenance
from financial_docs_copilot.domain.reports import ReportSentence

PROVENANCE = {
    "instrument_id": "syn-aml",
    "version_id": "syn-aml-v2",
    "provision_id": "p",
    "provision_path": "Part II > s.13",
    "char_start": 10,
    "char_end": 20,
}


def test_provenance_offsets_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="char_end"):
        Provenance.model_validate({**PROVENANCE, "char_end": 5})


def test_models_are_frozen_and_reject_unknown_fields() -> None:
    provenance = Provenance.model_validate(PROVENANCE)
    with pytest.raises(ValidationError):
        provenance.page = 3  # type: ignore[misc]
    with pytest.raises(ValidationError):
        Provenance.model_validate({**PROVENANCE, "confidence": 0.9})


def test_finding_is_suggested_by_default_and_has_no_confidence() -> None:
    finding = GapFinding(finding_id="f", obligation_id="o", coverage="missing", rationale="r")
    assert finding.review_status == "suggested"
    assert "confidence" not in GapFinding.model_fields  # INV-09
    with pytest.raises(ValidationError):
        GapFinding.model_validate(
            {"finding_id": "f", "obligation_id": "o", "coverage": "compliant", "rationale": "r"}
        )


def test_claim_needs_a_citation() -> None:
    with pytest.raises(ValidationError):
        Claim(claim_id="c", statement="s", citations=[])


def test_report_sentence_must_be_traceable() -> None:
    with pytest.raises(ValidationError, match="reference a finding, citation or change"):
        ReportSentence(text="The institution is compliant.")
    assert ReportSentence(text="See finding.", finding_ids=["f1"]).finding_ids == ["f1"]


def test_safe_error_code_is_constrained() -> None:
    with pytest.raises(ValidationError):
        SafeError(code="Traceback (most recent call last)", message="x")
    with pytest.raises(ValidationError):
        SafeError(code="ok", message="x" * 500)


def test_roles_are_ordered_and_reexported_by_core() -> None:
    from financial_docs_copilot.core import security

    assert security.Role is Role
    assert security.Principal is Principal
    assert Role.VIEWER < Role.ANALYST < Role.COMPLIANCE_OFFICER < Role.ADMIN
