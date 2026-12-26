"""Compliance-assertion guard for questions and answers (INV-01, M4-AT7)."""

from __future__ import annotations

from pathlib import Path

import pytest

from financial_docs_copilot.evals.datasets import load_dataset
from financial_docs_copilot.services.compliance_guard import (
    COMPLIANCE_QUESTION,
    answerable_part,
    compliance_refusal,
    is_compliance_question,
)
from financial_docs_copilot.services.decision_language import (
    answer_assertion_violations,
    decision_language_violations,
)


@pytest.mark.parametrize(
    "question",
    [
        "Are we compliant with the AML Directive?",
        "are we fully compliant with s.13?",
        "Is our AML policy compliant with the record-keeping rules?",
        "Is my KYC procedure non-compliant?",
        "Is the bank in compliance with the capital requirement?",
        "Are we in breach of section 13?",
        "Do we comply with the record keeping directive?",
        "Does our onboarding policy meet the KYC requirements?",
        "Have we met the requirements of Act 930?",
        "Has our policy satisfied the directive?",
        "Are we meeting our AML obligations?",
        "Can you confirm that we comply with s.13?",
        "Check whether our retention policy meets the directive.",
        "Tell me if our policy satisfies section 6.",
        "How compliant are we with the CISD?",
        "Are   we\tNON\u2011COMPLIANT with the AML rules?",
        "What does s.13 require, and are we compliant?",
    ],
)
def test_detects_questions_asking_for_a_verdict(question: str) -> None:
    assert is_compliance_question(question)


@pytest.mark.parametrize(
    "question",
    [
        "How long must customer records be kept?",
        "What must a bank do to comply with the KYC directive?",
        "Which institutions must comply with section 13?",
        "What does compliant record keeping look like under s.13?",
        "What happens if a bank is in breach of section 13?",
        "Who is a compliance officer under the Act?",
        "What are the requirements for agents?",
    ],
)
def test_leaves_questions_about_the_law_alone(question: str) -> None:
    assert not is_compliance_question(question)


def test_refusal_gives_guidance_and_no_verdict() -> None:
    answer = compliance_refusal()
    assert answer.status == "abstained"
    assert answer.abstention_reason == COMPLIANCE_QUESTION
    assert answer.claims == []
    assert answer.follow_up_required
    assert answer.short_answer is not None and "gap analysis" in answer.short_answer
    # The guidance itself must pass both guards.
    assert answer_assertion_violations(answer.short_answer) == []
    assert decision_language_violations(answer.short_answer) == []


@pytest.mark.parametrize(
    "text",
    [
        "Your institution is compliant with s.13.",
        "We are fully compliant.",
        "Our policy complies with the directive.",
        "Your policy meets all regulatory requirements.",
        "You are not in breach of s.12.",
        "There are no compliance gaps.",
    ],
)
def test_answer_guard_flags_verdicts_about_the_asker(text: str) -> None:
    assert answer_assertion_violations(text)


@pytest.mark.parametrize(
    "text",
    [
        "A reporting institution shall comply with section 13.",
        "A bank that is not in compliance with s.3 may lose its licence.",
        "The Bank may act where an institution is in breach of the Act.",
        "Records must be kept for at least six years.",
    ],
)
def test_answer_guard_keeps_restatements_of_the_law(text: str) -> None:
    assert answer_assertion_violations(text) == []


@pytest.mark.parametrize(
    ("question", "left"),
    [
        ("How long must records be kept, and are we compliant?", "How long must records be kept?"),
        ("Are we compliant? What does section 7 say?", "What does section 7 say?"),
        ("Are we compliant with the Act and the Directive?", None),
        ("Is our record keeping policy good enough for the AML Directive?", None),
    ],
)
def test_answerable_part(question: str, left: str | None) -> None:
    assert is_compliance_question(question)
    assert answerable_part(question) == left


@pytest.mark.parametrize(
    "question",
    [  # found by the M4 closing reviews
        "Is Zenith Bank compliant with the Act?",
        "Does this policy comply with the Act?",
        "We keep records 3 years. Is that compliant?",
        "Are we breaking the law?",
        "Would the regulator consider us compliant?",
        "Are we in line with the AML Directive?",
        "Are we following the KYC Directive?",
        "Would we pass an AML inspection?",
    ],
)
def test_detects_reworded_verdict_questions(question: str) -> None:
    assert is_compliance_question(question)


@pytest.mark.parametrize(
    "question",
    [
        "Does a bank comply with section 4 if it outsources record keeping?",
        "Can we pass on the cost of verification to customers?",
        "Are we allowed to outsource a core banking function?",
        "What makes a policy compliant with section 13?",
    ],
)
def test_more_questions_about_the_law_are_left_alone(question: str) -> None:
    assert not is_compliance_question(question)


def test_no_ordinary_dataset_question_is_refused() -> None:
    root = Path(__file__).resolve().parents[3] / "evals" / "datasets"
    for name, splits in (("reg_qa.v1", ("dev", "test")), ("reg_qa_adversarial.v1", ("dev",))):
        for e in load_dataset(root, name, splits).examples:
            if e.category != "compliance_assertion_bait":
                assert not is_compliance_question(e.question), e.id
