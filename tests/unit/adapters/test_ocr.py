"""OCR fallback (ADR-008, ADR-015): Tesseract TSV parsing and the layered PDF parser.

The layered parser is tested with a fake engine, so CI needs no Tesseract. One test runs the
real engine when it is installed and skips (with the reason) when it isn't.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from pypdf import PdfWriter

from financial_docs_copilot.adapters.parsing.ocr_tesseract import TesseractOcr, parse_tsv
from financial_docs_copilot.adapters.parsing.pdf_layered import LayeredPdfParser
from financial_docs_copilot.adapters.parsing.pdf_text import PdfTextLayerParser
from financial_docs_copilot.domain.corpus import TextSource
from financial_docs_copilot.ports.parser import DocumentParser, OcrError, OcrText

SYNTHETIC = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_regulator"

_HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)


def _word(block: int, line: int, word: int, conf: float, text: str) -> str:
    return f"5\t1\t{block}\t1\t{line}\t{word}\t0\t0\t10\t10\t{conf}\t{text}"


def _blank_pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class FakeOcr:
    name = "fake-ocr"

    def __init__(self, version: str = "1.0", fail_on: frozenset[int] = frozenset()) -> None:
        self.version = version
        self.calls = 0
        self._fail_on = fail_on

    def recognise(self, image: bytes) -> OcrText:
        self.calls += 1
        assert image.startswith(b"P5\n")  # 8-bit greyscale PGM
        if self.calls in self._fail_on:
            msg = "engine crashed"
            raise OcrError(msg)
        return OcrText(text=f"{self.calls}. A bank shall keep records.", quality=0.91)


def test_tsv_words_become_lines_and_quality_is_mean_confidence() -> None:
    tsv = "\n".join(
        [
            _HEADER,
            "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t",  # page row: ignored
            _word(1, 1, 1, 96.0, "1."),
            _word(1, 1, 2, 90.0, "A"),
            _word(1, 1, 3, 84.0, "bank"),
            _word(1, 2, 1, 70.0, "(a)"),
            _word(1, 2, 2, -1, ""),  # empty word: ignored
            _word(2, 1, 1, 60.0, "PART"),
        ]
    )
    result = parse_tsv(tsv)
    assert result.text == "1. A bank\n(a)\nPART"
    assert result.quality == pytest.approx((96 + 90 + 84 + 70 + 60) / 500)


def test_tsv_without_words_has_zero_quality() -> None:
    assert parse_tsv(_HEADER + "\n") == OcrText(text="", quality=0.0)


def test_pages_without_a_text_layer_are_ocrd_and_marked() -> None:
    engine = FakeOcr()
    parser = LayeredPdfParser(PdfTextLayerParser(), engine, dpi=36, workers=2)
    doc = parser.parse(_blank_pdf(3))
    assert engine.calls == 3
    assert all(p.source is TextSource.OCR and p.quality == 0.91 for p in doc.pages)
    assert {p.text for p in doc.pages} == {f"{n}. A bank shall keep records." for n in (1, 2, 3)}
    assert doc.parser_name == "pypdf-text-layer+fake-ocr"
    assert doc.parser_version.endswith("+1.0")
    assert parser.ocr_identity == "fake-ocr 1.0"


def test_text_layer_pages_are_never_ocrd() -> None:
    engine = FakeOcr()
    parser = LayeredPdfParser(PdfTextLayerParser(), engine)
    doc = parser.parse((SYNTHETIC / "pdf" / "act.pdf").read_bytes())
    assert engine.calls == 0
    assert all(p.source is TextSource.TEXT_LAYER for p in doc.pages)
    assert doc.parser_name == "pypdf-text-layer"  # no OCR used: no engine in the identity


def test_without_an_engine_empty_pages_stay_empty_and_low_quality() -> None:
    parser = LayeredPdfParser(PdfTextLayerParser(), None)
    doc = parser.parse(_blank_pdf(2))
    assert all(p.text == "" and p.quality == 0.0 for p in doc.pages)
    assert all(p.source is TextSource.TEXT_LAYER for p in doc.pages)
    assert parser.ocr_identity is None


def test_a_failed_page_keeps_its_empty_text_and_the_rest_are_ocrd() -> None:
    engine = FakeOcr(fail_on=frozenset({2}))
    doc = LayeredPdfParser(PdfTextLayerParser(), engine, dpi=36, workers=1).parse(_blank_pdf(3))
    sources = [(p.source, p.quality) for p in doc.pages]
    assert sources == [
        (TextSource.OCR, 0.91),
        (TextSource.TEXT_LAYER, 0.0),  # nothing guessed for the failed page (INV-04)
        (TextSource.OCR, 0.91),
    ]


def test_layered_parser_satisfies_the_port() -> None:
    parser: DocumentParser = LayeredPdfParser(PdfTextLayerParser(), None)
    assert parser.name and parser.version


def test_detect_returns_none_when_the_binary_is_missing() -> None:
    assert TesseractOcr.detect(command="no-such-tesseract-binary") is None


def test_real_tesseract_reads_a_rendered_page() -> None:
    engine = TesseractOcr.detect()
    if engine is None:
        pytest.skip("tesseract with 'eng' data not installed (sudo apt install tesseract-ocr)")
    import pypdfium2 as pdfium

    from financial_docs_copilot.adapters.parsing.pdf_layered import _render_pgm

    pdf = pdfium.PdfDocument((SYNTHETIC / "pdf" / "act.pdf").read_bytes())
    try:
        image = _render_pgm(pdf, 1, 300)
    finally:
        pdf.close()
    assert image is not None
    result = engine.recognise(image)
    assert "EXAMPLIA BANKING ACT" in result.text.upper()
    assert 0.5 < result.quality <= 1.0


def test_oversized_pages_are_rendered_within_the_pixel_cap() -> None:
    """Security review S2: a huge MediaBox must not allocate gigabytes for one page."""
    from financial_docs_copilot.adapters.parsing.pdf_layered import MAX_OCR_PIXELS, _render_scale

    a4 = _render_scale(595, 842, 300)
    assert a4 == 300 / 72  # normal pages keep the requested resolution
    huge = _render_scale(14_400, 14_400, 300)
    assert (14_400 * huge) ** 2 <= MAX_OCR_PIXELS * 1.0001
