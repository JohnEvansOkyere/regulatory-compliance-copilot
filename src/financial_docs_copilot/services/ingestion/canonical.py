"""Canonical text: the single string every provision offset points into (INV-05, M2-AT3).

Built from a parser's pages by normalising Unicode (NFC), line endings and spaces, trimming
each line, dropping blank lines, and removing page furniture: page numbers ("Page 3 of 10",
"- 4 -", "Page | v", a bare number or roman numeral at a page edge) and running headers or
footers (a line repeated at the top or bottom edge of many pages, e.g. "Act 930 Banks and
Specialised Deposit-Taking" or "PUBLIC"). Furniture is only peeled off page edges, so body
text that happens to repeat is never removed. Pages are
joined with a newline, and `page_starts` remembers where each page begins, so any offset maps
back to its page. The transformation is deterministic, so re-parsing the same bytes gives the
same text and the same offsets (M2-AT5).
"""

from __future__ import annotations

import bisect
import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import ParsedDocument

# Whole-line patterns for page furniture, removed anywhere on a page.
_FURNITURE = (
    re.compile(
        r"Page\s{0,3}\|?\s{0,3}(?:\d{1,4}|[ivxlc]{1,8}|[IVXLC]{1,8})(?:\s+of\s+\d{1,4})?",
        re.IGNORECASE,
    ),
    re.compile(r"[-\u2013\u2014]\s*\d{1,4}\s*[-\u2013\u2014]"),
)
# A bare page number (arabic or roman) is furniture only at a page edge.
_EDGE_NUMBER = re.compile(r"\d{1,4}|[ivxlc]{1,8}|[IVXLC]{1,8}")
# Running headers/footers: looked for in the first/last few lines of each page, and removed
# when the same line (ignoring case) is there on at least this share of pages. Digits are not
# ignored: body lines that differ only by a number ("1. A bank…", "2. A bank…") must stay.
_EDGE_TOP, _EDGE_BOTTOM = 4, 3
_REPEAT_SHARE, _REPEAT_MIN_PAGES = 0.3, 3
_INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\ufeff"))
_SPACES = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f\u3000]+")


@dataclass(frozen=True)
class CanonicalText:
    text: str
    page_starts: tuple[int, ...]  # page_starts[i] = offset where page i+1 begins
    furniture_removed: tuple[int, ...]  # lines dropped per page

    def page_of(self, offset: int) -> int:
        """1-based page number containing `offset`."""
        return max(1, bisect.bisect_right(self.page_starts, offset))

    @property
    def page_count(self) -> int:
        return len(self.page_starts)


def _clean_lines(raw: str) -> list[str]:
    text = unicodedata.normalize("NFC", raw).translate(_INVISIBLE)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return [s for s in (_SPACES.sub(" ", line).strip() for line in text.split("\n")) if s]


def _repeat_key(line: str) -> str:
    return line.casefold()


def _running_lines(pages: Sequence[list[str]]) -> frozenset[str]:
    """Keys of lines repeated at page edges often enough to be running headers/footers."""
    counts: dict[str, int] = {}
    for lines in pages:
        edge = {_repeat_key(x) for x in lines[:_EDGE_TOP] + lines[-_EDGE_BOTTOM:]}
        for key in edge:
            counts[key] = counts.get(key, 0) + 1
    needed = max(_REPEAT_MIN_PAGES, math.ceil(_REPEAT_SHARE * len(pages)))
    return frozenset(k for k, n in counts.items() if n >= needed)


def _drop_furniture(lines: list[str], running: frozenset[str]) -> tuple[list[str], int]:
    def edge_furniture(line: str) -> bool:
        return _repeat_key(line) in running or _EDGE_NUMBER.fullmatch(line) is not None

    body = [x for x in lines if not any(p.fullmatch(x) for p in _FURNITURE)]
    start, end = 0, len(body)
    while start < min(end, _EDGE_TOP) and edge_furniture(body[start]):
        start += 1
    while end > max(start, len(body) - _EDGE_BOTTOM) and edge_furniture(body[end - 1]):
        end -= 1
    kept = body[start:end]
    return kept, len(lines) - len(kept)


def build_canonical_text(document: ParsedDocument) -> CanonicalText:
    parts: list[str] = []
    starts: list[int] = []
    removed: list[int] = []
    offset = 0
    cleaned = [_clean_lines(page.text) for page in document.pages]
    running = _running_lines(cleaned)
    for page_lines in cleaned:
        lines, dropped = _drop_furniture(page_lines, running)
        page_text = "\n".join(lines)
        if parts:
            parts.append("\n")
            offset += 1
        starts.append(offset)
        removed.append(dropped)
        parts.append(page_text)
        offset += len(page_text)
    return CanonicalText(
        text="".join(parts), page_starts=tuple(starts), furniture_removed=tuple(removed)
    )


def line_spans(text: str) -> Sequence[tuple[int, int]]:
    """(start, end) of every line in `text`, newline excluded."""
    spans: list[tuple[int, int]] = []
    start = 0
    for line in text.split("\n"):
        spans.append((start, start + len(line)))
        start += len(line) + 1
    return spans
