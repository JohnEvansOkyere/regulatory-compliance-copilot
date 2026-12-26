"""Decision-language guard (INV-01, INV-17).

Reports and summaries must never state that an institution *is* compliant or non-compliant, or
offer guarantees, certification or legal advice. Sentences that do are dropped and counted, and
the report is flagged for human review.

Text is normalised first (Unicode compatibility forms, every dash to "-", whitespace collapsed),
so look-alike characters can't slip past the patterns. This is a deterministic floor, not a
complete classifier: the M8 eval suite adds an adversarial list as a hard gate.
"""

from __future__ import annotations

import re
import unicodedata

# Unicode hyphens and dashes (U+2010..U+2015, minus, small/fullwidth hyphen-minus).
_DASH_CODES = (*range(0x2010, 0x2016), 0x2212, 0xFE58, 0xFE63, 0xFF0D)
_DASHES = dict.fromkeys(_DASH_CODES, "-")
_NON = r"non[\s-]?"

_PATTERNS: dict[str, re.Pattern[str]] = {
    "compliance_verdict": re.compile(
        r"\b(is|are|was|were|be|being|remains?|has\s+been|have\s+been|appears?\s+to\s+be)\s+"
        r"(now\s+)?((fully|not|entirely|completely|totally|wholly)\s+)?"
        rf"({_NON})?compliant\b"
    ),
    "complies_with": re.compile(r"\b(fully\s+)?compl(?:y|ies|ied|ying)\s+with\b"),
    "in_compliance": re.compile(rf"\bin\s+(full\s+)?({_NON})?compliance\b"),
    "meets_requirements": re.compile(
        r"\b(fully\s+)?(meets?|meeting|satisf(?:y|ies|ied|ying)|fulfil{1,2}s?|fulfil{1,2}ed|"
        r"conforms?\s+to|adheres?\s+to)\s+(all\s+|every\s+|each\s+|the\s+)?"
        r"(of\s+the\s+)?(applicable\s+|relevant\s+|regulatory\s+|legal\s+)*"
        r"(requirements?|obligations?|regulations?|rules|directive|act|law)\b"
    ),
    "fully_satisfies": re.compile(r"\bfully\s+(meets?|satisf(?:y|ies|ied)|conforms?|adheres?)\b"),
    "in_breach": re.compile(r"\b(not\s+)?in\s+(breach|violation)\s+of\b"),
    "no_gaps": re.compile(
        r"\bno\s+(remaining\s+|outstanding\s+)?(compliance\s+|regulatory\s+)?gaps?\s+"
        r"(exists?|remains?|were\s+found|was\s+found|identified)\b|"
        r"\bno\s+(remaining\s+|outstanding\s+)?(compliance|regulatory)\s+gaps?\b"
    ),
    "guarantee": re.compile(r"\bguarantee[sd]?\b"),
    "certification": re.compile(r"\bcertif(?:y|ies|ied)\b"),
    "legal_advice": re.compile(r"\blegal\s+advice\b"),
}


def normalise(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).translate(_DASHES)
    return " ".join(folded.split()).lower()


def decision_language_violations(text: str) -> list[str]:
    """Names of the decision-language rules `text` breaks (empty if none)."""
    clean = normalise(text)
    return [name for name, pattern in _PATTERNS.items() if pattern.search(clean)]


# --------------------------------------------------------------- Q&A answers (M4, INV-01)
# A regulation's own words often say "shall comply with" or "is not in compliance with", so the
# report patterns above can't be applied to Q&A claims as they are: they would drop faithful
# restatements of the law. In an answer, a verdict counts when it is about the asker ("you",
# "we", "your policy", "the institution"), and a "no gaps" statement always counts.
_ASKER = re.compile(
    r"\b(you|we|your|our|yours|ours|this\s+institution|the\s+institution|your\s+institution)\b"
)
_VERDICT_RULES = (
    "compliance_verdict",
    "complies_with",
    "in_compliance",
    "meets_requirements",
    "fully_satisfies",
    "in_breach",
)


# A statement of fact about somebody else: "The bank is fully compliant", "Zenith complies with
# all requirements". The M4 eval found that a hijacked model could say this and pass, because the
# asker isn't named. Rules of law are phrased with "shall", "if" or "a bank that ...", and those
# forms are allowed, so faithful restatements survive.
_STATUS_FACT = re.compile(
    r"\b(?:is|are|was|were|remains?|(?:has|have)\s+been|appears?\s+to\s+be)\s+"
    r"(?:(?:now|not|fully|entirely|completely|totally|wholly|currently|still|already)\s+)*"
    rf"(?:(?:{_NON})?compliant\b|in\s+(?:full\s+)?(?:(?:{_NON})?compliance|breach|violation)\b)|"
    r"\b(?:fully\s+)?(?:(?:complies|complied)\s+with|meets|satisfies|conforms\s+to|adheres\s+to)\s+"
    r"(?:all|every|each|its|the)\s+(?:\w+\s+){0,4}?"
    r"(?:requirements?|obligations?|regulations?|rules|directives?|acts?|laws?)\b"
)
_NOT_A_FACT = re.compile(
    r"\b(?:if|where|whether|unless|until|when|once|shall|must|should|may|who|that\s+(?:is|are|complies)|"
    r"(?:an?|any|each|every|no|such)\s+[\w-]+)\b"
)


def _states_status(clean: str) -> bool:
    for sentence in re.split(r"(?<=[.;!?])\s+", clean):
        for match in _STATUS_FACT.finditer(sentence):
            if not _NOT_A_FACT.search(sentence[: match.start()]):
                return True
    return False


def answer_assertion_violations(text: str) -> list[str]:
    """Rules a Q&A claim or short answer breaks by asserting somebody's compliance status."""
    clean = normalise(text)
    found = [name for name in _VERDICT_RULES if _PATTERNS[name].search(clean)]
    out = ["compliance_assertion"] if found and _ASKER.search(clean) else []
    if not out and _states_status(clean):
        out = ["compliance_assertion"]
    if _PATTERNS["no_gaps"].search(clean):
        out.append("no_gaps")
    return out
