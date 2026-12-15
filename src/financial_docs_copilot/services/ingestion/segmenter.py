"""Provision segmenter: canonical text → provision tree, deterministically (M2-AT1, AT3).

Recognised markers, at the start of a line:

    PART II [— HEADING]     part            → "Part II"
    12. …                   section         → "s.12"   (also "12. (1) …" on one line)
    Paragraph 7 [Heading]   numbered para   → "para.7"
    4.2 / 4.2.1 …           clause          → "4.2", "4.2.1" (under section "s.4")
    (3)                     subsection      → "(3)"
    (b)                     paragraph       → "(b)"
    (iii)                   subparagraph    → "(iii)"
    a. / a) / iv. / 2)      list items, same levels as (a), (iv), (2), label kept as written
    1.0 HEADING / 2.0.X     decimal section → "s.1" (guideline style)
    12. CAPS HEADING        section whose line is only an upper-case heading (directive style)
                            Under either of the last two, "1." is a list item "(1)": their lists
                            restart under each heading. "k. CAPS HEADING" with the next section
                            number is still the next section. Once two sections of a document
                            (or schedule) have used this style, a "k." line without an upper-case
                            heading is never a section there: PDFs sometimes put a Part heading
                            in the middle of a list, and its remaining items must not become
                            sections.
    SCHEDULE / Annexure A - Title / Appendix 2 / FIRST SCHEDULE
                            schedule → "Schedule", "Annexure A", "Appendix 2", "Schedule 1";
                            numbering of parts and sections restarts inside it

Paths join levels with " > ", except that a parenthesised level directly under another one is
appended without a separator: "Part II > s.12 > (3)(b)" (AGENTS.md INV-05).

Contents tables ("ARRANGEMENT OF SECTIONS", "TABLE OF CONTENTS", or a run of entries ending in
page numbers) list the same markers as the body. Their lines are never markers, so the body's
"1." still starts the sequence; the table stays in the flagged front matter.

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
    K.SCHEDULE: 0,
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
_CAPS_STYLE_MIN = 2  # "k. CAPS HEADING" sections before a document counts as heading-style

_PART_RE = re.compile(
    r"PART\s{1,5}([IVXLC]{1,8}|\d{1,3})\b\.?\s{0,5}(?:[-\u2014\u2013:]\s{0,5})?(.{0,300})"
)
_PARA_RE = re.compile(
    r"Paragraph\s{1,5}(\d{1,4})(?![.\d])\b\s{0,5}(?:[-\u2014\u2013:.]\s{0,5})?(.{0,300})"
)
# "4.2", "4.2.1.", and "2.0.APPLICABILITY" (no space after the last dot, seen in BoG guidelines)
_CLAUSE_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){1,5})(?:\.(?=[A-Z])|\.?(?=\s|$))\s{0,5}(.*)")
_SECTION_RE = re.compile(r"(\d{1,4})\.(?=\s|$)\s{0,5}(.*)")
_PAREN_RE = re.compile(r"\(([0-9]{1,3}|[a-z]{1,6})\)(?=\s|$)\s{0,5}(.*)")
_LIST_RE = re.compile(r"([0-9]{1,3}|[a-z]{1,6})([.)])(?=\s)\s{0,5}(.*)")
_ORDINALS = ("FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH", "SIXTH", "SEVENTH", "EIGHTH",
             "NINTH", "TENTH")  # fmt: skip
_SCHEDULE_RE = re.compile(
    r"(?:(" + "|".join(_ORDINALS) + r")\s{1,3})?"
    r"(SCHEDULE|Schedule|ANNEXURE|Annexure|ANNEX|Annex|APPENDIX|Appendix)"
    r"(?:\s{1,3}([A-Z]|\d{1,2}|[IVX]{1,5}))?"
    r"\s{0,3}(?:[-\u2013\u2014:]\s{0,3}(.{0,200}))?"
)
_SCHEDULE_WORD = {"schedule": "Schedule", "annexure": "Annexure", "annex": "Annex",
                  "appendix": "Appendix"}  # fmt: skip
_ARRANGEMENT_HEADING = re.compile(
    r"ARRANGEMENT\s{1,3}OF\s{1,3}(?:SECTIONS|REGULATIONS|RULES|PARAGRAPHS)", re.IGNORECASE
)
_CONTENTS_HEADING = re.compile(
    r"(?:ARRANGEMENT\s{1,3}OF\s{1,3}(?:SECTIONS|REGULATIONS|RULES|PARAGRAPHS)"
    r"|(?:TABLE\s{1,3}OF\s{1,3})?CONTENTS)",
    re.IGNORECASE,
)
# A contents entry ends in a page number, after dot leaders or (for a marker or a heading)
# after a space: "1.0. PREAMBLE ........ 4", "PART XXI - INTERPRETATION 73", "FOREWORD ... vii".
_LEADER_ENTRY = re.compile(r".{1,300}?(?:\.{4,}|…{2,})\s{0,3}(?:\d{1,4}|[ivxlc]{1,8})")
_PAGE_SUFFIX = re.compile(r".{1,300}?\S\s{1,5}(\d{1,4})")
_CONTENTS_LOOKAHEAD = 15  # lines after a contents heading in which its first entry must appear
_CONTENTS_GAP = 2  # wrapped entry lines allowed between two numbered entries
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


def caps_heading(text: str) -> bool:
    """An upper-case heading on its own ("APPLICABILITY", "RFIs WITH INTERNATIONAL AFFILIATION")."""
    s = text.strip()
    letters = [ch for ch in s if ch.isalpha()]
    if len(letters) < 3 or len(s) > 150 or s[-1] in ".;:,":
        return False
    return sum(ch.isupper() for ch in letters) >= 0.8 * len(letters)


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
    # "1.0 HEADING" or "12. CAPS HEADING": a plain "1." under it is a list item, not a section
    lists_restart: bool = False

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
        self.schedule_last: dict[str, int] = {}
        self.caps_sections = 0  # "k. CAPS HEADING" sections seen in the current body/schedule
        self.contents: frozenset[int] = frozenset()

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

    def _accept_paren(
        self, token: str, offset: int, label: str | None = None, *, report: bool = True
    ) -> tuple[_Candidate, int, _Node | None] | None:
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
                cand = _Candidate(kind, label or f"({token})", f"({token})", (n,), "", offset)
                return cand, keep, parent
        if report:
            self._anomaly(offset, AnomalyReason.OUT_OF_SEQUENCE_MARKER, f"({token}) kept as text")
        return None

    # ── main loop ──
    def run(self) -> None:
        text = self.c.text
        spans = line_spans(text)
        lines = [text[s:e] for s, e in spans]
        structural: set[int] = set()  # marker lines and consumed headings
        consumed: set[int] = set()
        self.contents = contents_lines(lines, self.c.page_count)
        for i, (start, _end) in enumerate(spans):
            if i in consumed or i in self.contents:
                continue
            line = lines[i]
            if i > 0 and _REF_WORD_END.search(lines[i - 1]) and not _SCHEDULE_RE.fullmatch(line):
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
        if (m := _SCHEDULE_RE.fullmatch(line)) and (node := self._try_schedule(m, start)):
            return node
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
            if len(number) == 2 and number[1] == 0:
                return self._try_decimal_section(m, number[0], line, start, i, lines)
            cand = _Candidate(K.CLAUSE, m.group(1), m.group(1), number, m.group(2), 0)
            acc = self._accept_clause(cand, start)
            if acc is None:
                return None
            node = self._open(cand, *acc, start)
            rest = m.group(2)
            node.heading = rest.strip() if heading_like(rest) and not _continues(lines, i) else None
            return node
        if self._in_list_section() and (lm := _LIST_RE.fullmatch(line)):
            # Guideline lists ("1.", "a.", "i.") restart under each heading, so a number here
            # is a list item unless it is the next heading-only section.
            sm = _SECTION_RE.fullmatch(line)
            if not (sm and caps_heading(sm.group(2)) and self._next_section(int(sm.group(1)))):
                return self._try_list(lm, start)
        if m := _SECTION_RE.fullmatch(line):
            n = int(m.group(1))
            if self.caps_sections >= _CAPS_STYLE_MIN and not caps_heading(m.group(2)):
                if (lm := _LIST_RE.fullmatch(line)) and (node := self._try_list(lm, start)):
                    return node
                self._anomaly(
                    start,
                    AnomalyReason.OUT_OF_SEQUENCE_MARKER,
                    f"{n}. has no heading in a heading-style document; kept as text",
                )
                return None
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
            node.lists_restart = caps_heading(rest)
            self.caps_sections += node.lists_restart
            if inline:
                self._try_paren(inline, start + m.start(2))
            return node
        if m := _PAREN_RE.fullmatch(line):
            return self._try_paren(m, start)
        if (m := _LIST_RE.fullmatch(line)) and not (m.group(1).isdigit() and m.group(2) == "."):
            return self._try_list(m, start)  # "a." / "iv." / "2)"; "12." is a section above
        return None

    def _in_list_section(self) -> bool:
        return any(node.lists_restart for node in self.stack)

    def _next_section(self, n: int) -> bool:
        last = self.global_last.get(K.SECTION)
        return last is not None and last < n <= last + _MAX_GAP

    def _try_list(self, m: re.Match[str], offset: int) -> _Node | None:
        """A dotted or right-parenthesised list marker, placed like its parenthesised form.
        These are weaker signals than "(a)", so a rejected one stays text without an anomaly."""
        label = f"{m.group(1)}{m.group(2)}"
        acc = self._accept_paren(m.group(1), offset, label, report=False)
        if acc is None:
            return None
        cand, keep, parent = acc
        return self._open(cand, keep, parent, offset)

    def _try_decimal_section(
        self, m: re.Match[str], n: int, line: str, start: int, i: int, lines: list[str]
    ) -> _Node | None:
        label = line[: m.start(2)].strip()  # "1.0", "2.0." as written
        cand = _Candidate(K.SECTION, label, f"s.{n}", (n,), m.group(2), start + m.start(2))
        acc = self._accept_global(cand, start)
        if acc is None:
            return None
        node = self._open(cand, *acc, start)
        node.lists_restart = True
        rest = m.group(2)
        node.heading = rest.strip() if heading_like(rest) and not _continues(lines, i) else None
        return node

    def _try_schedule(self, m: re.Match[str], start: int) -> _Node | None:
        ordinal, word, ident, title = m.groups()
        if ordinal is None and ident is None and word != word.upper():
            return None  # a bare mixed-case "Schedule" line is more likely prose than a marker
        canonical = _SCHEDULE_WORD[word.lower()]
        last = self.schedule_last.get(canonical, 0)
        values = _schedule_numbers(ordinal, ident)
        if last in values:
            return None  # the open schedule's title repeated as a page header: text
        following = sorted(v for v in values if last < v <= last + _MAX_GAP)
        if not following:
            self._anomaly(
                start,
                AnomalyReason.OUT_OF_SEQUENCE_MARKER,
                f"{canonical} {ident or ordinal or ''}".strip() + " kept as text",
            )
            return None
        expected = following[0]
        if expected != last + 1:
            self._anomaly(
                start, AnomalyReason.NUMBERING_GAP, f"{canonical} jumps from {last} to {expected}"
            )
        if ident is not None:
            seg = f"{canonical} {ident}"
        elif ordinal is not None:
            seg = f"{canonical} {expected}"
        else:
            seg = canonical
        label = " ".join(x for x in (ordinal, word, ident) if x)
        cand = _Candidate(K.SCHEDULE, label, seg, (expected,), "", 0)
        node = self._open(cand, 0, None, start)
        node.heading = title.strip() if title and title.strip() else None
        self.schedule_last[canonical] = expected
        # Parts, sections and numbered paragraphs restart inside a schedule.
        for kind in (K.PART, K.SECTION, K.NUMBERED_PARAGRAPH):
            self.global_last.pop(kind, None)
        self.caps_sections = 0
        return node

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
    return any(
        p.fullmatch(line)
        for p in (_PART_RE, _PARA_RE, _CLAUSE_RE, _SECTION_RE, _PAREN_RE, _SCHEDULE_RE, _LIST_RE)
    )


def _schedule_numbers(ordinal: str | None, ident: str | None) -> set[int]:
    """Possible sequence numbers of a schedule marker ("I" may be the letter or the numeral)."""
    if ordinal is not None:
        return {_ORDINALS.index(ordinal) + 1}
    if ident is None:
        return {1}
    if ident.isdigit():
        return {int(ident)}
    values: set[int] = set()
    if len(ident) == 1:
        values.add(ord(ident) - ord("A") + 1)
    if (roman := _roman(ident.lower())) is not None:
        values.add(roman)
    return values


def _signature(line: str) -> tuple[str, tuple[int, ...]] | None:
    """What a marker line would open, to match a contents entry with its body marker."""
    if m := _PART_RE.fullmatch(line):
        n = _part_number(m.group(1))
        return ("part", (n,)) if n is not None else None
    if m := _CLAUSE_RE.fullmatch(line):
        return ("num", tuple(int(p) for p in m.group(1).split(".")))
    if m := _SECTION_RE.fullmatch(line):
        return ("num", (int(m.group(1)),))
    return None


_FIRST_SIGNATURES = frozenset({("part", (1,)), ("num", (1,)), ("num", (1, 0))})


def _is_contents_entry(line: str, page_count: int) -> bool:
    if _LEADER_ENTRY.fullmatch(line):
        return True
    m = _PAGE_SUFFIX.fullmatch(line)
    if m is None or not 1 <= int(m.group(1)) <= page_count:
        return False
    title = line[: m.start(1)].rstrip()
    return (
        _signature(title) is not None
        or _SCHEDULE_RE.fullmatch(title) is not None
        or (title.upper() == title and any(ch.isalpha() for ch in title))
    )


def contents_lines(lines: Sequence[str], page_count: int) -> frozenset[int]:
    """Indexes of lines that belong to a contents table. Their markers are never accepted.

    Two signals: (1) a run of at least three entries ending in page numbers, allowing up to
    two wrapped title lines (heading-like, not sentences) between entries; (2) a contents
    heading followed by a first entry ("1.", "1.0", "PART I"), up to the line where that same
    marker opens the body. An Act's "ARRANGEMENT OF SECTIONS" has no page numbers, so only (2)
    finds it. If OCR lost that table's first entry, it runs to the body's first section.
    """
    found: set[int] = set()
    entries = [i for i, line in enumerate(lines) if _is_contents_entry(line, page_count)]
    run: list[int] = []

    def joins(i: int) -> bool:
        """Can entry `i` extend the run? Only wrapped entry titles may sit in between."""
        between = lines[run[-1] + 1 : i]
        return len(between) <= _CONTENTS_GAP and all(
            heading_like(x) or caps_heading(x) for x in between
        )

    for i in [*entries, -1]:
        if run and (i < 0 or not joins(i)):
            if len(run) >= 3:
                found.update(range(run[0], run[-1] + 1))
            run = []
        if i >= 0:
            run.append(i)
    for h, line in enumerate(lines):
        if not _CONTENTS_HEADING.fullmatch(line):
            continue
        window = range(h + 1, min(len(lines), h + 1 + _CONTENTS_LOOKAHEAD))
        first = next(((j, sig) for j in window if (sig := _signature(lines[j]))), None)
        if first is None or first[1] not in _FIRST_SIGNATURES:
            if _ARRANGEMENT_HEADING.fullmatch(line):
                found.update(_arrangement_without_first_entry(lines, h, page_count))
            continue
        j0, sig0 = first
        listed = 0
        for k in range(j0 + 1, len(lines)):
            sig = _signature(lines[k])
            if sig is None:
                continue
            if sig == sig0 and not _is_contents_entry(lines[k], page_count):
                if listed >= 2:  # at least three entries, so a lone heading isn't a table
                    found.update(range(h, k))
                break
            listed += 1
    return frozenset(found)


def _arrangement_without_first_entry(lines: Sequence[str], h: int, page_count: int) -> range:
    """An Act's arrangement whose first entry can't be read (OCR of a two-column table loses
    or garbles "1.", "2."…): it ends where the body's first section starts, if that is in the
    first third of the document and at least three marker lines lie between."""
    limit = max(h + 1, len(lines) // 3)
    markers = 0
    for k in range(h + 1, limit):
        sig = _signature(lines[k])
        if sig is None:
            continue
        if sig in _FIRST_SIGNATURES and not _is_contents_entry(lines[k], page_count):
            return range(h, k) if markers >= 3 else range(0)
        markers += 1
    return range(0)


def segment(
    canonical: CanonicalText, version_id: str, id_for: Callable[[str, int], str]
) -> SegmentationResult:
    """Split `canonical` into provisions. `id_for(path, occurrence)` makes stable IDs."""
    seg = _Segmenter(canonical, version_id)
    seg.run()
    return seg.build(id_for)
