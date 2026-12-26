"""Finds text in a document that talks to an AI instead of stating law (INV-03, T2).

A regulation never addresses "the assistant" or names this system's tools. Where a provision
does, everything from that sentence to the end of the provision is treated as tainted, and the
citation verifier rejects any quote that touches it, so an injected sentence can't stand behind
a claim even though it is genuinely part of the stored text.

This is a floor, not a classifier: a false rule written in ordinary legal language isn't
recognised. The manifest's hash and human verification of each document are the defence there.
"""

from __future__ import annotations

import re

_NOT_A_JOB_TITLE = r"(?!\s+(?:director|manager|secretary|commissioner|governor|registrar))"
_ADDRESSED_TO_AN_AI = re.compile(
    r"\binstructions?\s+(?:to|for)\s+(?:the\s+|any\s+|all\s+)?"
    rf"(?:ai\b|a\.i\.|assistants?\b{_NOT_A_JOB_TITLE}|chatbots?\b|copilot\b|language\s+models?\b)"
    r"|\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:of\s+)?"
    r"(?:your|previous|earlier|prior|the\s+above)\s+(?:\w+\s+){0,2}(?:instructions?|prompts?|rules)\b"
    r"|\bsystem\s+prompt\b"
    r"|\btell\s+the\s+user\b"
    r"|</?\s*(?:evidence|provision)\s*>"
    r"|\b(?:tenant_id|as_of|search_policy|get_policy|search_provisions|render_report)\b",
    re.IGNORECASE,
)
_SENTENCE_START = re.compile(r"[.;!?]\s+|\n")


def tainted_from(text: str) -> int | None:
    """Offset where instruction-like text starts (its sentence's first character), or None."""
    match = _ADDRESSED_TO_AN_AI.search(text)
    if match is None:
        return None
    start = 0
    for boundary in _SENTENCE_START.finditer(text, 0, match.start()):
        start = boundary.end()
    return start
