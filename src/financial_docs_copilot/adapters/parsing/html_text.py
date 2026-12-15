"""HTML parser (standard library). Block elements become lines; scripts and styles are dropped.

The whole document is one "page". Markup is never interpreted beyond text extraction, so an
uploaded page can't change behaviour (INV-03).
"""

from __future__ import annotations

from html.parser import HTMLParser

from financial_docs_copilot.domain.corpus import ParsedDocument, ParsedPage, TextSource
from financial_docs_copilot.ports.parser import ParseError

_BLOCK = frozenset(
    {
        "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
        "section", "article", "header", "footer", "table", "ul", "ol", "dt", "dd",
        "blockquote", "pre", "title",
    }
)  # fmt: skip
_SKIP = frozenset({"script", "style", "noscript", "template", "head"})


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self._skip_depth += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self.parts.append(data)


class HtmlParser:
    name = "stdlib-html"
    version = "1"

    def parse(self, data: bytes) -> ParsedDocument:
        try:
            markup = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            msg = "HTML must be UTF-8"
            raise ParseError(msg) from exc
        collector = _TextCollector()
        collector.feed(markup)
        collector.close()
        lines = (" ".join(line.split()) for line in "".join(collector.parts).splitlines())
        text = "\n".join(line for line in lines if line)
        if not text:
            msg = "HTML has no text"
            raise ParseError(msg)
        page = ParsedPage(number=1, text=text, source=TextSource.HTML, quality=1.0)
        return ParsedDocument(
            pages=(page,),
            parser_name=self.name,
            parser_version=self.version,
            media_type="text/html",
        )
