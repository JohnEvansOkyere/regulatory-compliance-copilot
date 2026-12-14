"""Decision-language guard (INV-01, INV-17).

Reports and summaries must never state that an institution *is* compliant or non-compliant, or
offer guarantees, certification or legal advice. Sentences that do are dropped and counted, and
the report is flagged for human review.
"""

from __future__ import annotations

import re

_PATTERNS: dict[str, re.Pattern[str]] = {
    "compliance_verdict": re.compile(
        r"\b(is|are|was|were|be|being|remains?)\s+(now\s+)?(fully\s+|not\s+)?(non-?)?compliant\b",
        re.IGNORECASE,
    ),
    "complies_with": re.compile(r"\b(fully\s+)?compl(?:y|ies|ied)\s+with\b", re.IGNORECASE),
    "in_compliance": re.compile(r"\bin\s+(full\s+)?(non-?)?compliance\b", re.IGNORECASE),
    "guarantee": re.compile(r"\bguarantee[sd]?\b", re.IGNORECASE),
    "certification": re.compile(r"\bcertif(?:y|ies|ied)\b", re.IGNORECASE),
    "legal_advice": re.compile(r"\blegal\s+advice\b", re.IGNORECASE),
}


def decision_language_violations(text: str) -> list[str]:
    """Names of the decision-language rules `text` breaks (empty if none)."""
    return [name for name, pattern in _PATTERNS.items() if pattern.search(text)]
