"""Provision segmenter: canonical text → provision tree, deterministically (M2-AT1, AT3).

Recognised markers, at the start of a line:

    PART II [— HEADING]     part            → "Part II"
    12. …                   section         → "s.12"   (also "12. (1) …" on one line)
    Paragraph 7 [Heading]   numbered para   → "para.7"
    4.2 / 4.2.1 …           clause          → "4.2", "4.2.1" (under section "s.4")
    (3)                     subsection      → "(3)"
    (b)                     paragraph       → "(b)"
    (iii)                   subparagraph    → "(iii)"

Paths join levels with " > ", except that a parenthesised level directly under another one is
appended without a separator: "Part II > s.12 > (3)(b)" (AGENTS.md INV-05).

A line is accepted as a marker only if its number continues the sequence (next sibling, or the
first child of an open provision). Anything else stays in the current provision's text and is
recorded as an anomaly, so wrapped lines such as "(a) of subsection (2)" can't open a provision.
Every character after the first marker belongs to exactly one provision; text before it is
flagged as front matter. Nothing is dropped.

All patterns are anchored and bounded (no nested quantifiers), so hostile input can't cause
catastrophic backtracking (INV-03).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from financial_docs_copilot.domain.corpus import (
    AnomalyReason,
    FlaggedSpan,
    FlagReason,
    Provision,
    ProvisionKind,
    SegmentationAnomaly,
)
from financial_docs_copilot.services.ingestion.canonical import CanonicalText, line_spans

K = ProvisionKind

_RANK = {
    K.PART: 1,
    K.SECTION: 2,
    K.NUMBERED_PARAGRAPH: 2,
    # clauses rank by depth: "4.2" → 3, "4.2.1" → 4 (see _clause_rank)
    K.SUBSECTION: 20,
    K.PARAGRAPH: 21,
    K.SUBPARAGRAPH: 22,
}
_PAREN_KINDS = frozenset({K.SUBSECTION, K.PARAGRAPH, K.SUBPARAGRAPH})
_MAX_GAP = 5  # sections may skip repealed numbers; a bigger jump is treated as body text

_PART_RE = re.compile(
    r"PART\s{1,5}([IVXLC]{1,8}|\d{1,3})\b\.?\s{0,5}(?:[-\u2014\u2013:]\s{0,5})?(.{0,300})"
)
_PARA_RE = re.compile(
    r"Paragraph\s{1,5}(\d{1,4})(?![.\d])\b\s{0,5}(?:[-\u2014\u2013:.]\s{0,5})?(.{0,300})"
)
_CLAUSE_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){1,5})\.?(?=\s|$)\s{0,5}(.*)")
_SECTION_RE = re.compile(r"(\d{1,4})\.(?=\s|$)\s{0,5}(.*)")
_PAREN_RE = re.compile(r"\(([0-9]{1,3}|[a-z]{1,6})\)(?=\s|$)\s{0,5}(.*)")
_REF_WORD_END = re.compile(
    r"\b(?:sections?|subsections?|paragraphs?|subparagraphs?|regulations?|clauses?|Part|PART)$"
)
_STOP_END = frozenset(
    [
        "a",
        "an",
        "and",
        "any",
        "are",
        "as",
        "be",
        "by",
        "for",
        "from",
        "if",
        "in",
        "include",
        "includes",
        "including",
        "is",
        "may",
        "must",
        "of",
        "on",
        "or",
        "shall",
        "that",
        "the",
        "to",
        "under",
        "when",
        "where",
        "whether",
        "which",
        "who",
        "with",
    ]
)
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def _roman(token: str) -> int | None:
    """Value of a lower-case roman numeral, or None if it isn't a canonical one."""
    if not token or any(ch not in _ROMAN for ch in token):
        return None
    total = 0
    for i, ch in enumerate(token):
        value = _ROMAN[ch]
        nxt = _ROMAN[token[i + 1]] if i + 1 < len(token) else 0
        total += -value if value < nxt else value
    return total if total > 0 and _to_roman(total) == token else None


def _to_roman(value: int) -> str:
    out = []
    for n, s in ((100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"),
                 (4, "iv"), (1, "i")):  # fmt: skip
        while value >= n:
            out.append(s)
            value -= n
    return "".join(out)


def _part_number(token: str) -> int | None:
    return int(token) if token.isdigit() else _roman(token.lower())


def heading_like(text: str) -> bool:
    """A short title line: no closing punctuation, capitalised, not ending in a function word."""
    s = text.strip()
    if not s or len(s) > 100 or s[-1] in ".;:," or s[0] in "(\"\u201c'\u2018":
        return False
    if not (s[0].isupper() or s[0].isdigit()):
        return False
    words = s.split()
    return len(words) <= 12 and words[-1].lower() not in _STOP_END


def _continues(lines: list[str], i: int) -> bool:
    """Does line `i + 1` carry on the sentence of line `i` (a wrapped line, not a new one)?
    "3. In this Directive, … institution\nhas reasonable grounds …": line 3 is text, not a
    run-in heading, even though it has no closing punctuation."""
    nxt = lines[i + 1].lstrip() if i + 1 < len(lines) else ""
    return bool(nxt) and nxt[0].islower()


@dataclass
class _Node:
    kind: ProvisionKind
    rank: int
    label: str
    seg: str
    number: tuple[int, ...]
    start: int
    parent: _Node | None
    heading: str | None = None
    path: str = ""
    depth: int = 0
    last_child: dict[ProvisionKind, tuple[int, ...]] = field(default_factory=dict)
    end: int = 0  # own text end
    subtree_end: int = 0

    def __post_init__(self) -> None:
        if self.parent is None:
            self.path = self.seg
            self.depth = 0
        else:
            joiner = "" if self.kind in _PAREN_KINDS and self.parent.kind in _PAREN_KINDS else " > "
            self.path = f"{self.parent.path}{joiner}{self.seg}"
            self.depth = self.parent.depth + 1


@dataclass(frozen=True)
class SegmentationResult:
    provisions: tuple[Provision, ...]
    flagged: tuple[FlaggedSpan, ...]
    anomalies: tuple[SegmentationAnomaly, ...]


@dataclass(frozen=True)
class _Candidate:
    kind: ProvisionKind
    label: str
    seg: str
    number: tuple[int, ...]
    rest: str
    rest_offset: int  # absolute offset of `rest`


class _Segmenter:
    def __init__(self, canonical: CanonicalText, version_id: str) -> None:
        self.c = canonical
        self.version_id = version_id
        self.stack: list[_Node] = []
        self.nodes: list[_Node] = []
        self.anomalies: list[SegmentationAnomaly] = []
        self.global_last: dict[ProvisionKind, int] = {}

    # ── helpers ──
    def _anomaly(self, offset: int, reason: AnomalyReason, detail: str) -> None:
        self.anomalies.append(
            SegmentationAnomaly(
                version_id=self.version_id,
                char_start=offset,
                page=self.c.page_of(offset),
                reason=reason,
                detail=detail,
            )
        )

    def _parent_for(self, rank: int) -> tuple[int, _Node | None]:
        """Index into the stack that would remain, and the parent, for a marker of `rank`."""
        keep = len(self.stack)
        while keep and self.stack[keep - 1].rank >= rank:
            keep -= 1
        return keep, self.stack[keep - 1] if keep else None

    def _open(self, cand: _Candidate, keep: int, parent: _Node | None, start: int) -> _Node:
        del self.stack[keep:]
        rank = _clause_rank(cand.number) if cand.kind is K.CLAUSE else _RANK[cand.kind]
        node = _Node(cand.kind, rank, cand.label, cand.seg, cand.number, start, parent)
        if parent is not None:
            parent.last_child[cand.kind] = cand.number
        self.stack.append(node)
        self.nodes.append(node)
        return node

    # ── sequence checks ──
    def _accept_global(self, cand: _Candidate, offset: int) -> tuple[int, _Node | None] | None:
        """Parts, sections and numbered paragraphs number continuously through the document."""
        n = cand.number[0]
        last = self.global_last.get(cand.kind)
        if last is None:
            first_ok = n == 1
            if not first_ok:
                self._anomaly(
                    offset,
                    AnomalyReason.UNEXPECTED_FIRST_NUMBER,
                    f"first {cand.kind} is {cand.label}",
                )
        elif not (last < n <= last + (1 if cand.kind is K.PART else _MAX_GAP)):
            self._anomaly(
                offset,
                AnomalyReason.OUT_OF_SEQUENCE_MARKER,
                f"{cand.label} after {cand.kind} {last}; kept as text",
            )
            return None
        elif n != last + 1:
            self._anomaly(
                offset, AnomalyReason.NUMBERING_GAP, f"{cand.kind} jumps from {last} to {n}"
            )
        rank = _RANK[cand.kind]
        if cand.kind is not K.PART:
            # A section never sits under another section or clause, even if a numbered
            # paragraph style and a section style are mixed.
            rank = _RANK[K.SECTION]
        keep, parent = self._parent_for(rank)
        self.global_last[cand.kind] = n
        return keep, parent

    def _accept_clause(self, cand: _Candidate, offset: int) -> tuple[int, _Node | None] | None:
        prefix = cand.number[:-1]
        for keep in range(len(self.stack), 0, -1):
            node = self.stack[keep - 1]
            if node.kind in (K.SECTION, K.CLAUSE) and node.number == prefix:
                last = node.last_child.get(K.CLAUSE)
                expected = 1 if last is None else last[-1] + 1
                if cand.number[-1] == expected:
                    return keep, node
                break
        self._anomaly(
            offset, AnomalyReason.OUT_OF_SEQUENCE_MARKER, f"clause {cand.label} kept as text"
        )
        return None

    def _accept_paren(self, token: str, offset: int) -> tuple[_Candidate, int, _Node | None] | None:
        options: list[tuple[ProvisionKind, int]] = []
        if token.isdigit():
            options.append((K.SUBSECTION, int(token)))
        else:
            roman = _roman(token)
            letter = ord(token) - ord("a") + 1 if len(token) == 1 else None
            # A letter that continues an open (a), (b) … list wins over a roman numeral, so
            # "(i)" after "(h)" is a paragraph and "(i)" under "(i)" is a subparagraph.
            if letter is not None:
                keep, parent = self._parent_for(_RANK[K.PARAGRAPH])
                last = parent.last_child.get(K.PARAGRAPH) if parent else None
                if last is not None and last[0] + 1 == letter:
                    options.append((K.PARAGRAPH, letter))
            if roman is not None:
                options.append((K.SUBPARAGRAPH, roman))
            if letter is not None:
                options.append((K.PARAGRAPH, letter))
        for kind, n in options:
            keep, parent = self._parent_for(_RANK[kind])
            last = parent.last_child.get(kind) if parent else None
            if (last is None and n == 1) or (last is not None and n == last[0] + 1):
                cand = _Candidate(kind, f"({token})", f"({token})", (n,), "", offset)
                return cand, keep, parent
        self._anomaly(offset, AnomalyReason.OUT_OF_SEQUENCE_MARKER, f"({token}) kept as text")
        return None

    # ── main loop ──
    def run(self) -> None:
        text = self.c.text
        spans = line_spans(text)
        lines = [text[s:e] for s, e in spans]
        structural: set[int] = set()  # marker lines and consumed headings
        consumed: set[int] = set()
        for i, (start, _end) in enumerate(spans):
            if i in consumed:
                continue
            line = lines[i]
            if i > 0 and _REF_WORD_END.search(lines[i - 1]):
                continue  # "… under section\n12 …" is a wrapped reference, not a marker
            node = self._try_line(line, start, i, lines, spans, structural, consumed)
            if node is not None:
                structural.add(i)

    def _try_line(
        self,
        line: str,
        start: int,
        i: int,
        lines: list[str],
        spans: Sequence[tuple[int, int]],
        structural: set[int],
        consumed: set[int],
    ) -> _Node | None:
        if m := _PART_RE.fullmatch(line):
            n = _part_number(m.group(1))
            if n is None:
                return None
            cand = _Candidate(K.PART, f"PART {m.group(1)}", f"Part {m.group(1)}", (n,), "", 0)
            acc = self._accept_global(cand, start)
            if acc is None:
                return None
            node = self._open(cand, *acc, start)
            rest = m.group(2).strip()
            if rest:
                node.heading = rest
            elif i + 1 < len(lines) and self._is_part_title(i + 1, lines):
                node.heading = lines[i + 1]
                consumed.add(i + 1)
                structural.add(i + 1)
            return node
        if m := _PARA_RE.fullmatch(line):
            cand = _Candidate(
                K.NUMBERED_PARAGRAPH, f"Paragraph {m.group(1)}", f"para.{m.group(1)}",
                (int(m.group(1)),), m.group(2), start + m.start(2),
            )  # fmt: skip
            acc = self._accept_global(cand, start)
            if acc is None:
                return None
            node = self._open(cand, *acc, start)
            node.heading = m.group(2).strip() if heading_like(m.group(2)) else None
            return node
        if m := _CLAUSE_RE.fullmatch(line):
            number = tuple(int(p) for p in m.group(1).split("."))
            cand = _Candidate(K.CLAUSE, m.group(1), m.group(1), number, m.group(2), 0)
            acc = self._accept_clause(cand, start)
            if acc is None:
                return None
            node = self._open(cand, *acc, start)
            node.heading = m.group(2).strip() if heading_like(m.group(2)) else None
            return node
        if m := _SECTION_RE.fullmatch(line):
            n = int(m.group(1))
            cand = _Candidate(K.SECTION, f"{n}.", f"s.{n}", (n,), m.group(2), start + m.start(2))
            acc = self._accept_global(cand, start)
            if acc is None:
                return None
            rest = m.group(2)
            heading: str | None = None
            node_start = start
            inline = _PAREN_RE.fullmatch(rest)
            if not inline and heading_like(rest) and not _continues(lines, i):
                heading = rest.strip()
            elif self._can_steal(i, lines, structural):
                heading = lines[i - 1]
                node_start = spans[i - 1][0]
                structural.add(i - 1)
            node = self._open(cand, *acc, node_start)
            node.heading = heading
            if inline:
                self._try_paren(inline, start + m.start(2))
            return node
        if m := _PAREN_RE.fullmatch(line):
            return self._try_paren(m, start)
        return None

    def _try_paren(self, m: re.Match[str], offset: int) -> _Node | None:
        acc = self._accept_paren(m.group(1), offset)
        if acc is None:
            return None
        cand, keep, parent = acc
        return self._open(cand, keep, parent, offset)

    def _is_part_title(self, j: int, lines: list[str]) -> bool:
        title = lines[j]
        if not heading_like(title) or _starts_marker(title):
            return False
        # An upper-case line is a part title. A mixed-case one is taken only if the next line
        # isn't a section, because then it is that section's marginal heading.
        nxt = lines[j + 1] if j + 1 < len(lines) else ""
        return title.upper() == title or not _SECTION_RE.fullmatch(nxt)

    def _can_steal(self, i: int, lines: list[str], structural: set[int]) -> bool:
        """Is the line above section `i` its marginal heading ("Interpretation\n2. In …")?"""
        if i == 0 or (i - 1) in structural:
            return False
        prev = lines[i - 1]
        if not heading_like(prev) or _starts_marker(prev):
            return False
        if i - 2 < 0 or (i - 2) in structural:
            return True
        return lines[i - 2].rstrip()[-1:] in (".", ";", ":")

    # ── output ──
    def build(self, id_for: Callable[[str, int], str]) -> SegmentationResult:
        text = self.c.text
        ordered = sorted(self.nodes, key=lambda n: n.start)
        for idx, node in enumerate(ordered):
            nxt = ordered[idx + 1].start if idx + 1 < len(ordered) else len(text)
            node.end = node.start + len(text[node.start : nxt].rstrip())
        for node in reversed(ordered):
            node.subtree_end = max(node.end, node.subtree_end)
            if node.parent is not None:
                node.parent.subtree_end = max(node.parent.subtree_end, node.subtree_end)
        ids: dict[int, str] = {}
        seen: dict[str, int] = {}
        provisions: list[Provision] = []
        for node in ordered:
            occurrence = seen.get(node.path, 0)
            seen[node.path] = occurrence + 1
            if occurrence:
                self._anomaly(node.start, AnomalyReason.NUMBERING_GAP, f"duplicate {node.path}")
            pid = id_for(node.path, occurrence)
            ids[id(node)] = pid
            own = text[node.start : node.end]
            provisions.append(
                Provision(
                    id=pid,
                    version_id=self.version_id,
                    parent_id=ids[id(node.parent)] if node.parent is not None else None,
                    kind=node.kind,
                    path=node.path,
                    label=node.label,
                    heading=node.heading,
                    text=own,
                    char_start=node.start,
                    char_end=node.end,
                    subtree_char_end=node.subtree_end,
                    page_start=self.c.page_of(node.start),
                    page_end=self.c.page_of(max(node.start, node.end - 1)),
                    depth=node.depth,
                    content_hash=hashlib.sha256(own.encode()).hexdigest(),
                )
            )
        flagged: list[FlaggedSpan] = []
        first = ordered[0].start if ordered else len(text)
        front = text[:first].rstrip()
        if front.strip():
            flagged.append(
                FlaggedSpan(
                    version_id=self.version_id,
                    char_start=0,
                    char_end=len(front),
                    page=1,
                    reason=FlagReason.FRONT_MATTER,
                )
            )
        self.anomalies.sort(key=lambda a: a.char_start)
        return SegmentationResult(tuple(provisions), tuple(flagged), tuple(self.anomalies))


def _clause_rank(number: tuple[int, ...]) -> int:
    return 1 + len(number)


def _starts_marker(line: str) -> bool:
    return any(p.fullmatch(line) for p in (_PART_RE, _PARA_RE, _CLAUSE_RE, _SECTION_RE, _PAREN_RE))


def segment(
    canonical: CanonicalText, version_id: str, id_for: Callable[[str, int], str]
) -> SegmentationResult:
    """Split `canonical` into provisions. `id_for(path, occurrence)` makes stable IDs."""
    seg = _Segmenter(canonical, version_id)
    seg.run()
    return seg.build(id_for)
