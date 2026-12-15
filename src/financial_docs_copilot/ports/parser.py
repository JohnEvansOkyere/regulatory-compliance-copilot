"""Document parsing port (INV-16). Turns stored bytes into raw page text, nothing more.

Structure (provisions, definitions, cross-references) is the ingestion service's job, so every
parser feeds the same deterministic segmenter. Parsers must not drop or reorder text silently:
a page they can't read comes back with empty text and a low `quality`, so it is reported and
routed to review (ADR-008).
"""

from __future__ import annotations

from typing import Protocol

from financial_docs_copilot.domain.corpus import ParsedDocument


class ParseError(Exception):
    """The input isn't a readable document of this parser's type (corrupt, encrypted, empty)."""


class DocumentParser(Protocol):
    name: str
    version: str

    def parse(self, data: bytes) -> ParsedDocument: ...
