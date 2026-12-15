"""Render the synthetic regulator sources (Markdown-compatible plain text) to PDF.

Usage: uv run python scripts/build_synthetic_corpus.py

Each source line is drawn as written. Lines longer than the page width wrap at word boundaries,
and every page gets a "Page N of M" footer, as real gazette PDFs do, so parsing tests meet the
same wrapping and page furniture. Output is byte-for-byte reproducible (reportlab invariant
mode), and the PDFs are committed so CI never needs this script.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "synthetic_regulator"
SOURCES = ROOT / "sources"
OUT = ROOT / "pdf"

WRAP_AT = 95
LINES_PER_PAGE = 40
FONT = "Helvetica"
SIZE = 10
LEADING = 15
MARGIN = 60


def _layout(text: str) -> list[list[str]]:
    lines: list[str] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        lines.extend(textwrap.wrap(raw, WRAP_AT, break_long_words=False, break_on_hyphens=False))
    return [lines[i : i + LINES_PER_PAGE] for i in range(0, len(lines), LINES_PER_PAGE)]


def render(source: Path, target: Path) -> int:
    pages = _layout(source.read_text(encoding="utf-8"))
    canvas = Canvas(str(target), pagesize=A4, invariant=1)
    canvas.setTitle(source.stem)
    width, height = A4
    for number, page in enumerate(pages, start=1):
        canvas.setFont(FONT, SIZE)
        y = height - MARGIN
        for line in page:
            canvas.drawString(MARGIN, y, line)
            y -= LEADING
        canvas.drawCentredString(width / 2, MARGIN / 2, f"Page {number} of {len(pages)}")
        canvas.showPage()
    canvas.save()
    return len(pages)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for source in sorted(SOURCES.glob("*.md")):
        pages = render(source, OUT / f"{source.stem}.pdf")
        print(f"{source.name} -> pdf/{source.stem}.pdf ({pages} pages)")


if __name__ == "__main__":
    main()
