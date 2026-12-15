"""PDF text-layer parser (pypdf). Reads each page's embedded text, never images.

Pages with too little text are returned with `quality=0.0` so the pipeline can send them to the
OCR fallback or to review (ADR-008). This adapter never guesses missing text.
"""

from __future__ import annotations

import io
from importlib.metadata import version as _dist_version

import pypdf
from pypdf.errors import PdfReadError

from financial_docs_copilot.domain.corpus import ParsedDocument, ParsedPage, TextSource
from financial_docs_copilot.ports.parser import ParseError

# A page with fewer visible characters than this has no usable text layer (scanned image,
# cover graphic). Tuned on the real corpus in M2 slice 3.
MIN_TEXT_CHARS = 20


class PdfTextLayerParser:
    name = "pypdf-text-layer"

    def __init__(self, min_text_chars: int = MIN_TEXT_CHARS) -> None:
        self.version = _dist_version("pypdf")
        self._min_chars = min_text_chars

    def parse(self, data: bytes) -> ParsedDocument:
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                msg = "encrypted PDFs are not supported"
                raise ParseError(msg)
            pages = []
            for number, page in enumerate(reader.pages, start=1):
                text = page.extract_text() or ""
                visible = sum(1 for ch in text if not ch.isspace())
                pages.append(
                    ParsedPage(
                        number=number,
                        text=text,
                        source=TextSource.TEXT_LAYER,
                        quality=1.0 if visible >= self._min_chars else 0.0,
                    )
                )
        except PdfReadError as exc:
            msg = f"unreadable PDF: {type(exc).__name__}"
            raise ParseError(msg) from exc
        if not pages:
            msg = "PDF has no pages"
            raise ParseError(msg)
        return ParsedDocument(
            pages=tuple(pages),
            parser_name=self.name,
            parser_version=self.version,
            media_type="application/pdf",
        )
