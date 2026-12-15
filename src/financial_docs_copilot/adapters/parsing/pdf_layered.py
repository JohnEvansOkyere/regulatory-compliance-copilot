"""PDF parser: text layer first, OCR fallback per page (ADR-008, ADR-015).

Every page is read from the PDF's text layer. Pages with no usable text layer (quality 0.0,
e.g. scanned images or image-only covers) are rendered to greyscale and passed to the OCR
engine. Each page records where its text came from (`source`) and its quality, so the
ingestion report can list OCR'd and low-quality pages for human review.

Without an engine, or if OCR fails on a page, the page keeps its empty text and quality 0.0.
Nothing is guessed (INV-04). The parser's name and version name the OCR engine only when OCR
was used, so a later sync with a different engine creates a new version row (INV-14).
"""

from __future__ import annotations

import os
from concurrent.futures import Future, ThreadPoolExecutor

import pypdfium2 as pdfium

from financial_docs_copilot.adapters.parsing.pdf_text import PdfTextLayerParser
from financial_docs_copilot.domain.corpus import ParsedDocument, ParsedPage, TextSource
from financial_docs_copilot.ports.parser import OcrEngine, OcrError, OcrText, ParseError

DEFAULT_DPI = 300


class LayeredPdfParser:
    def __init__(
        self,
        text_layer: PdfTextLayerParser,
        ocr: OcrEngine | None,
        *,
        dpi: int = DEFAULT_DPI,
        workers: int | None = None,
    ) -> None:
        self._text = text_layer
        self._ocr = ocr
        self._dpi = dpi
        self._workers = max(1, workers if workers is not None else (os.cpu_count() or 2) // 2)
        self.name = text_layer.name
        self.version = text_layer.version

    @property
    def ocr_identity(self) -> str | None:
        """'<engine> <version>' when OCR is available, else None."""
        return f"{self._ocr.name} {self._ocr.version}" if self._ocr is not None else None

    def parse(self, data: bytes) -> ParsedDocument:
        document = self._text.parse(data)
        missing = [p.number for p in document.pages if p.quality == 0.0]
        if not missing or self._ocr is None:
            return document
        results = self._ocr_pages(data, missing, self._ocr)
        if not results:
            return document
        pages = tuple(
            ParsedPage(
                number=p.number,
                text=results[p.number].text,
                source=TextSource.OCR,
                quality=results[p.number].quality,
            )
            if p.number in results
            else p
            for p in document.pages
        )
        return document.model_copy(
            update={
                "pages": pages,
                "parser_name": f"{self._text.name}+{self._ocr.name}",
                "parser_version": f"{self._text.version}+{self._ocr.version}",
            }
        )

    def _ocr_pages(self, data: bytes, numbers: list[int], ocr: OcrEngine) -> dict[int, OcrText]:
        """OCR text per page number. Pages whose rendering or OCR failed are left out."""
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            msg = f"PDF can't be rendered for OCR: {type(exc).__name__}"
            raise ParseError(msg) from exc
        results: dict[int, OcrText] = {}
        try:
            with ThreadPoolExecutor(max_workers=self._workers) as pool:
                # Rendering stays on this thread (pdfium isn't thread-safe); only the OCR
                # subprocesses run in parallel. At most 2 x workers images are held at once.
                pending: dict[int, Future[OcrText]] = {}
                for number in numbers[:MAX_OCR_PAGES]:
                    image = _render_pgm(pdf, number, self._dpi)
                    if image is not None:
                        pending[number] = pool.submit(ocr.recognise, image)
                    if len(pending) >= 2 * self._workers:
                        _collect(pending, results)
                _collect(pending, results)
        finally:
            pdf.close()
        return results


def _collect(pending: dict[int, Future[OcrText]], results: dict[int, OcrText]) -> None:
    for number, future in pending.items():
        try:
            results[number] = future.result()
        except OcrError:
            continue
    pending.clear()


# Resource caps for untrusted PDFs (M2 security review S2). An A4 page at 300 dpi is ~8.7 MP; a
# page whose size would exceed the pixel cap is rendered at a lower scale instead, and pages
# beyond the page cap are left unread (they stay low-quality pages for human review).
MAX_OCR_PIXELS = 40_000_000
MAX_OCR_PAGES = 400


def _render_scale(width_pt: float, height_pt: float, dpi: int) -> float:
    scale = dpi / 72
    area = max(width_pt * height_pt, 1.0)
    if area * scale * scale > MAX_OCR_PIXELS:
        scale = (MAX_OCR_PIXELS / area) ** 0.5
    return scale


def _render_pgm(pdf: pdfium.PdfDocument, number: int, dpi: int) -> bytes | None:
    """Page `number` (1-based) as an 8-bit greyscale PGM image, or None if it can't render."""
    try:
        page = pdf[number - 1]
        try:
            width_pt, height_pt = page.get_size()
            bitmap = page.render(scale=_render_scale(width_pt, height_pt, dpi), grayscale=True)
            width, height, stride = int(bitmap.width), int(bitmap.height), int(bitmap.stride)
            raw = bytes(bitmap.buffer)
            channels = int(bitmap.n_channels)
        finally:
            page.close()
    except pdfium.PdfiumError:
        return None
    if channels != 1:
        return None
    rows = (
        raw
        if stride == width
        else b"".join(raw[y * stride : y * stride + width] for y in range(height))
    )
    return b"P5\n%d %d\n255\n" % (width, height) + rows
