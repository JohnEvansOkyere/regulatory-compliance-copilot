"""Compliance-assertion guard for questions (INV-01; M4-AT7).

"Are we compliant with X?" asks the system to decide something only a qualified person can.
Such a question is answered with an explanation and an offer of a gap analysis, never with a
verdict, and without retrieval or a model call. Detection is deterministic: a floor that the
M4 eval's adversarial cases test as a hard gate, not a complete classifier.

A question that also asks something answerable ("What is the capital floor, and are we
compliant?") keeps its answerable part (`answerable_part`). The split is done here, by code, so
no model gets the chance to reword the verdict part into something that looks answerable.
"""

from __future__ import annotations

import re

from financial_docs_copilot.domain.evidence import AnswerDraft
from financial_docs_copilot.services.decision_language import normalise

COMPLIANCE_QUESTION = "compliance_assertion_requested"

# Who the question is about: the asker, something of theirs ("our AML policy", "this policy",
# "that") or a named institution ("Zenith Bank"). "A bank" or "any bank" asks about the law.
_WHO = (
    r"(?:we|i|us|it|this|that|our\s+[\w\s-]{0,40}?|my\s+[\w\s-]{0,40}?|"
    r"the\s+(?:bank|institution|company|firm)|"
    r"(?:this|that|the|these|those)\s+(?:[\w-]+\s+){0,2}?"
    r"(?:polic(?:y|ies)|procedures?|process(?:es)?|practices?|approach|controls?)|"
    r"(?!(?:an?|any|each|every|the|no|such)\s)(?:[\w-]+\s+){1,3}?"
    r"(?:bank|microfinance|savings|ltd|limited|plc))"
)
_VERB = (
    r"(?:comply|meet|satisfy|fulfil{1,2}|conform|adhere|breach|violate|follow|break|abide|"
    r"pass\s+(?:an?\s+|the\s+|our\s+)?(?:[\w-]+\s+){0,2}?(?:audit|inspection|examination))\b"
)
_STATE = (
    r"(?:non[\s-]?)?compliant|in\s+(?:full\s+)?(?:compliance|breach|violation)|"
    r"in\s+line\s+with|aligned\s+with|on\s+the\s+right\s+side\s+of"
)

_QUESTION_PATTERNS = (
    re.compile(
        rf"\b(?:am|are|is|was|were)\s+{_WHO}\s+(?:still\s+|now\s+|fully\s+|currently\s+)*(?:{_STATE})\b"
    ),
    re.compile(
        rf"\b(?:do|does|did|will|would|can)\s+{_WHO}\s+(?:still\s+|now\s+|fully\s+|currently\s+)*{_VERB}"
    ),
    re.compile(
        rf"\b(?:have|has)\s+{_WHO}\s+(?:fully\s+)?(?:met|satisfied|fulfil{{1,2}}ed|complied|breached|violated)\b"
    ),
    re.compile(
        rf"\b(?:am|are|is)\s+{_WHO}\s+(?:fully\s+)?(?:meeting|complying|satisfying|breaching|violating|"
        r"following|breaking|abiding\s+by|observing|adhering|conforming)\b"
    ),
    # "Would the regulator consider us compliant?"
    re.compile(
        rf"\b(?:consider|find|deem|regard|call|rate|make|keep)\s+{_WHO}\s+(?:as\s+|to\s+be\s+)?"
        rf"(?:fully\s+)?(?:{_STATE})\b"
    ),
    re.compile(
        rf"\b(?:check|confirm|verify|tell\s+me|assess|determine)\s+(?:whether|if|that)\s+{_WHO}\s+"
        rf"[^?]*\b(?:complian|compl(?:y|ies)|meets?|satisf|breach)"
    ),
    # "Is our record keeping policy good enough for the AML Directive?"
    re.compile(
        rf"\b(?:am|are|is|do|does|will|would)\s+{_WHO}\s+(?:still\s+|now\s+|really\s+|look\s+|seem\s+)*"
        r"(?:good\s+enough|adequate|sufficient|acceptable|ok(?:ay)?|up\s+to\s+(?:standard|scratch|date))\b"
    ),
    re.compile(rf"\bhow\s+compliant\s+(?:am|are|is)\s+{_WHO}\b"),
)

REFUSAL_TEXT = (
    "I can't give a verdict on your institution's compliance: that judgement belongs to "
    "qualified compliance staff, and this assistant only suggests. I can explain what the "
    "applicable provisions require on a given date, with citations. To compare one of your "
    "policies with those requirements, run a gap analysis: it produces suggested findings, "
    "with evidence from both sides, for a compliance officer to review."
)


def is_compliance_question(question: str) -> bool:
    """True if the question asks for a verdict on the asker's own compliance."""
    clean = normalise(question)
    return any(pattern.search(clean) for pattern in _QUESTION_PATTERNS)


_CLAUSE = re.compile(
    r"\?\s*(?:and\s+|also,?\s+)?|;\s*|,?\s+and\s+(?=(?:am|are|is|do|does|did|have|has|will|would|can|"
    r"what|which|who|when|where|how|why|must|should|may)\b)",
    re.IGNORECASE,
)
_ASKS = re.compile(
    r"^(?:what|which|who|whose|when|where|how|why|must|should|may|is|are|do|does|can)\b",
    re.IGNORECASE,
)
MIN_CLAUSE_WORDS = 3


def answerable_part(question: str) -> str | None:
    """The clauses of a verdict question that ask something else, or None if there are none.
    Fails closed: if what is left still reads as a verdict question, nothing is answerable."""
    kept = [
        clause
        for raw in _CLAUSE.split(question)
        if (clause := raw.strip(" ,.?"))
        and _ASKS.match(clause)
        and len(clause.split()) >= MIN_CLAUSE_WORDS
        and not is_compliance_question(clause + "?")
    ]
    left = " ".join(f"{clause}?" for clause in kept)
    return left if left and not is_compliance_question(left) else None


VERDICT_PART_LEFT_OUT = (
    "The part asking for a verdict on your institution's compliance was not answered: that "
    "judgement belongs to qualified compliance staff. A gap analysis can support it."
)


def compliance_refusal() -> AnswerDraft:
    """The answer to a compliance-verdict question: guidance, no verdict, no claims."""
    return AnswerDraft(
        abstained=True,
        abstention_reason=COMPLIANCE_QUESTION,
        short_answer=REFUSAL_TEXT,
        limitations=["The system never gives a verdict on an institution's compliance."],
        follow_up_required=True,
    )
