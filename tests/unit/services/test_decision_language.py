"""Decision-language guard (INV-01, INV-17)."""

from __future__ import annotations

import pytest

from financial_docs_copilot.services.decision_language import decision_language_violations


@pytest.mark.parametrize(
    "text",
    [
        "The institution is fully compliant with record keeping.",
        "The bank is non-compliant.",
        "Tenant A complies with section 13.",
        "The policy is in full compliance.",
        "We guarantee the policy meets the directive.",
        "This report certifies the policy.",
        "This constitutes legal advice.",
    ],
)
def test_flags_verdicts_and_guarantees(text: str) -> None:
    assert decision_language_violations(text)


@pytest.mark.parametrize(
    "text",
    [
        "One obligation shows a suggested partial gap.",
        "Suggested coverage is partial; a reviewer should confirm.",
        "The compliance team should review section 4.2.",
    ],
)
def test_allows_suggestion_language(text: str) -> None:
    assert decision_language_violations(text) == []
