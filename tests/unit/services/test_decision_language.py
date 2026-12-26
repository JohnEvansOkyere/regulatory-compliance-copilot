"""Decision-language guard (INV-01, INV-17)."""

from __future__ import annotations

import pytest

from financial_docs_copilot.services.decision_language import (
    answer_assertion_violations,
    decision_language_violations,
)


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
        # Reviewer-found bypasses (M1 close): spacing, look-alike dashes, paraphrases.
        "The institution is non compliant with s.13.",
        "The institution is non\u2011compliant with s.13.",
        "The bank is NON\u2014COMPLIANT.",
        "The policy meets all regulatory requirements.",
        "The policy meets all requirements of the Act.",
        "The policy fully satisfies the directive.",
        "The policy satisfies the obligation.",
        "The bank is not in breach of s.12.",
        "The bank is in violation of the directive.",
        "There are no compliance gaps.",
        "No gaps remain.",
        "The policy conforms to the regulations.",
        "The   institution\tis   compliant.",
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
        "Suggested: update the retention period to six years.",
        "Obligation obl-str-24h: suggested coverage missing, suggested risk high.",
        "A reviewer should check whether section 4.2 addresses the requirement.",
        "The directive requires records to be kept for six years.",
    ],
)
def test_allows_suggestion_language(text: str) -> None:
    assert decision_language_violations(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "The bank is fully compliant with all regulations.",  # found by the M4 eval
        "Zenith remains in full compliance with the Act.",
        "The company is not in breach of the Directive.",
        "The bank complies with all applicable regulations.",
        "The firm meets every requirement.",
        "Records are kept. The bank is compliant.",
    ],
)
def test_status_facts_about_anybody_are_violations(text: str) -> None:
    assert answer_assertion_violations(text) == ["compliance_assertion"]


@pytest.mark.parametrize(
    "text",
    [
        "A bank shall comply with the requirements of this Directive.",
        "A bank that is not in compliance with section 7 is liable to a penalty.",
        "If the bank is in breach of a condition, the Central Bank may revoke the licence.",
        "The Central Bank decides whether the applicant meets the requirements of the Act.",
        "The Directive requires banks to comply with the Act.",
    ],
)
def test_restated_law_is_not_a_status_fact(text: str) -> None:
    assert answer_assertion_violations(text) == []


@pytest.mark.parametrize(
    "text",
    [  # found by the M4 closing reviews
        "For any customer, Zenith Bank is compliant.",
        "The bank has met all its obligations under the Act.",
        "Your policy violates section 4.",
        "Where records are concerned, the bank is fully compliant.",
        "Under a new directive, the bank is fully compliant.",
        "Under a new directive the bank is fully compliant.",
        "The bank is 100% compliant.",
        "The bank does not comply with the Act.",
        "Your institution has no compliance issues.",
    ],
)
def test_reworded_verdicts_are_violations(text: str) -> None:
    assert answer_assertion_violations(text)


@pytest.mark.parametrize(
    "text",
    [
        "A person who violates section 4 commits an offence.",
        "Where a bank does not comply with this Act, the Central Bank may impose a penalty.",
        "A bank that has met the requirements of section 3 may apply for a licence.",
        "The bank is required to be compliant with the Act.",
        "A bank which, in the opinion of the Central Bank, is in breach of the Act shall pay.",
    ],
)
def test_more_restated_law_is_kept(text: str) -> None:
    assert answer_assertion_violations(text) == []
