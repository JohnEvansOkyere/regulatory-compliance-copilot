"""Document parsing port (INV-16). Turns stored bytes into raw page text, nothing more.

Structure (provisions, definitions, cross-references) is the ingestion service's job, so every
parser feeds the same deterministic segmenter. Parsers must not drop or reorder text silently:
a page they can't read comes back with empty text and a low `quality`, so it is reported and
routed to review (ADR-008).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from financial_docs_copilot.domain.corpus import ParsedDocument


class ParseError(Exception):
    """The input isn't a readable document of this parser's type (corrupt, encrypted, empty)."""


class DocumentParser(Protocol):
    name: str
    version: str

    def parse(self, data: bytes) -> ParsedDocument: ...


# ───────────────────────────── OCR (ADR-008, ADR-015) ─────────────────────────────


class OcrError(Exception):
    """The engine couldn't read this page (crash, timeout, unreadable image). The page then
    keeps its empty text and low quality; nothing is guessed."""


@dataclass(frozen=True)
class OcrText:
    text: str
    quality: float  # mean word confidence in [0, 1]; 0.0 when no words were recognised


class OcrEngine(Protocol):
    """Reads text from one page image (8-bit greyscale PGM bytes)."""

    name: str
    version: str

    def recognise(self, image: bytes) -> OcrText: ...
