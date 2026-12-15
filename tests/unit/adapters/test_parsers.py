"""DocumentParser adapters: PDF text layer and HTML."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from pypdf import PdfWriter

from financial_docs_copilot.adapters.parsing.html_text import HtmlParser
from financial_docs_copilot.adapters.parsing.pdf_text import PdfTextLayerParser
from financial_docs_copilot.domain.corpus import TextSource
from financial_docs_copilot.ports.parser import DocumentParser, ParseError

SYNTHETIC = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_regulator"


def _blank_pdf(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_adapters_satisfy_the_port() -> None:
    parsers: list[DocumentParser] = [PdfTextLayerParser(), HtmlParser()]
    assert all(p.name and p.version for p in parsers)


def test_pdf_pages_keep_order_and_report_source() -> None:
    doc = PdfTextLayerParser().parse((SYNTHETIC / "pdf" / "act.pdf").read_bytes())
    assert [p.number for p in doc.pages] == [1, 2]
    assert all(p.source is TextSource.TEXT_LAYER and p.quality == 1.0 for p in doc.pages)
    assert doc.pages[0].text.startswith("EXAMPLIA BANKING ACT")
    assert doc.media_type == "application/pdf" and doc.parser_version


def test_page_without_text_layer_has_zero_quality_not_invented_text() -> None:
    doc = PdfTextLayerParser().parse(_blank_pdf(2))
    assert [(p.text.strip(), p.quality) for p in doc.pages] == [("", 0.0), ("", 0.0)]


@pytest.mark.parametrize("data", [b"", b"not a pdf at all", b"%PDF-1.7\n%%EOF"])
def test_unreadable_pdf_raises_parse_error(data: bytes) -> None:
    with pytest.raises(ParseError):
        PdfTextLayerParser().parse(data)


def test_encrypted_pdf_is_refused() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt("secret")
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(ParseError, match="encrypted"):
        PdfTextLayerParser().parse(buf.getvalue())


def test_html_blocks_become_lines_and_scripts_are_dropped() -> None:
    doc = HtmlParser().parse((SYNTHETIC / "guideline_draft.html").read_bytes())
    (page,) = doc.pages
    assert page.source is TextSource.HTML
    lines = page.text.split("\n")
    assert lines[0] == "DRAFT GUIDELINE ON DIGITAL ONBOARDING, 2026"
    assert "Paragraph 1 Purpose" in lines
    assert "scripts are ignored" not in page.text and "margin" not in page.text
    assert "“remote onboarding”" in page.text  # entities decoded


@pytest.mark.parametrize("data", [b"", b"<html><body>   </body></html>", "café".encode("latin-1")])
def test_bad_html_raises_parse_error(data: bytes) -> None:
    with pytest.raises(ParseError):
        HtmlParser().parse(data)
