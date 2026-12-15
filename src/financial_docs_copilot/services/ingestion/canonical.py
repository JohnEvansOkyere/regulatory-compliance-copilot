"""Canonical text: the single string every provision offset points into (INV-05, M2-AT3).

Built from a parser's pages by normalising Unicode (NFC), line endings and spaces, trimming
each line, dropping blank lines, and removing page furniture (running page numbers). Pages are
joined with a newline, and `page_starts` remembers where each page begins, so any offset maps
back to its page. The transformation is deterministic, so re-parsing the same bytes gives the
same text and the same offsets (M2-AT5).
"""

from __future__ import annotations

import bisect
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import ParsedDocument

# Whole-line patterns for page furniture. Conservative: a bare number on its own line is only
# treated as furniture when it is the first or last line of a page.
_FURNITURE = (
    re.compile(r"Page\s+\d{1,4}(?:\s+of\s+\d{1,4})?", re.IGNORECASE),
    re.compile(r"[-\u2013\u2014]\s*\d{1,4}\s*[-\u2013\u2014]"),
)
_EDGE_NUMBER = re.compile(r"\d{1,4}")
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


def _drop_furniture(lines: list[str]) -> tuple[list[str], int]:
    kept: list[str] = []
    last = len(lines) - 1
    for i, line in enumerate(lines):
        if any(p.fullmatch(line) for p in _FURNITURE) or (
            i in (0, last) and _EDGE_NUMBER.fullmatch(line)
        ):
            continue
        kept.append(line)
    return kept, len(lines) - len(kept)


def build_canonical_text(document: ParsedDocument) -> CanonicalText:
    parts: list[str] = []
    starts: list[int] = []
    removed: list[int] = []
    offset = 0
    for page in document.pages:
        lines, dropped = _drop_furniture(_clean_lines(page.text))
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
