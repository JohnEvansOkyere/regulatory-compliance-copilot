"""Word tokens used for unit budgets and keyword matching.

Budgets count whitespace-separated words, not model tokens: no tokenizer dependency, and
the same count everywhere. A model's own tokenizer would give somewhat larger numbers.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

_SPAN = re.compile(r"\S+")
_TERM = re.compile(r"[a-z0-9]+")


def word_spans(text: str) -> Iterator[tuple[int, int]]:
    """(start, end) of each whitespace-separated word."""
    for m in _SPAN.finditer(text):
        yield m.start(), m.end()


def terms(text: str) -> list[str]:
    """Lower-case alphanumeric terms, numbers kept ('12', '2024'), punctuation dropped.
    Keyword matching keeps section numbers and amounts (RAG_DESIGN §2.2)."""
    return _TERM.findall(text.lower())
