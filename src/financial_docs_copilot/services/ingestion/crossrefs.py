"""Cross-reference extraction and resolution, rule-based (M2-AT2).

Recognised forms (keywords case-insensitive, whitespace may include line breaks):

    section 12 / section 12(3)(b) / sections 6 and 7 / section 6 or 7
    paragraph 4.2 / paragraph 4.3(a) / paragraph 7
    subsection (2) / subsection (2)(a)                  relative to the current section
    paragraph (b)                                       relative to the current subsection
    paragraph (a) of subsection (2)                     relative to the current section
    subsection (2) of section 4
    Part III

followed optionally by "of this Act|Directive|…" (same instrument) or "of [the] <name>[, 2025]
[(Act 930)]" (another instrument). Other instruments are identified only through an explicit
alias table (reference numbers and short titles from the catalogue), never by guessing
(INV-04). A reference that names an instrument outside the corpus is kept with
`target_instrument_id=None` and its name in `external_instrument_ref`.

Resolution maps the normalised target (path without the Part prefix) to a provision of the
target version, which the caller chooses through `lookup` (e.g. the version in force when the
citing version took effect). Unresolved references are kept and reported, never dropped.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import CrossReference, Provision, ProvisionKind

K = ProvisionKind

_LABEL = r"(?:[0-9]{1,3}|[a-z]{1,6})"
_REF = rf"\d{{1,4}}(?:\.\d{{1,3}}){{0,5}}(?:\s?\({_LABEL}\)){{0,6}}"
_SEP = r"\s{0,5}(?:,|\b(?i:and|or)\b)\s{0,5}"

_P_PARA_OF_SUB = re.compile(
    r"\b(?i:paragraph)\s{1,5}\(([a-z]{1,6})\)\s{1,5}(?i:of)\s{1,5}(?i:subsection)\s{1,5}\((\d{1,3})\)"
)
_P_SUB_OF_SECTION = re.compile(
    r"\b(?i:subsection)\s{1,5}\((\d{1,3})\)\s{1,5}(?i:of)\s{1,5}(?i:section)\s{1,5}(\d{1,4})\b"
)
_P_NUMBERED = re.compile(
    rf"\b(?P<kw>(?i:sections?|paragraphs?|regulations?|clauses?))\s{{1,5}}"
    rf"(?P<items>{_REF}(?:{_SEP}{_REF}){{0,10}})"
)
_P_SUBSECTION = re.compile(
    rf"\b(?i:subsections?)\s{{1,5}}\((\d{{1,3}})\)((?:\s?\({_LABEL}\)){{0,4}})"
)
_P_PARA_LETTER = re.compile(r"\b(?i:paragraphs?)\s{1,5}\(([a-z]{1,6})\)")
_P_PART = re.compile(r"\bPart\s{1,5}([IVXLC]{1,8})\b")

_ITEM = re.compile(rf"\d{{1,4}}(?:\.\d{{1,3}}){{0,5}}(?:\s?\({_LABEL}\)){{0,6}}")
_PARENS = re.compile(rf"\(({_LABEL})\)")

_TAIL_SELF = re.compile(
    r"\s{1,5}of\s{1,5}this\s{1,5}(?:Act|Directive|Notice|Guidelines?|Regulations?|Circular|Code)\b"
)
_TAIL_OF = re.compile(r"\s{1,5}of\s{1,5}(?:the\s{1,5})?")
_INSTRUMENT_NAME = re.compile(
    r"(?P<name>[A-Z][\w\u2019'\-]{0,40}(?:\s{1,3}[\w\u2019'\-]{1,40}){0,10}?\s{0,3}"
    r"(?:Act|Directive|Notice|Guidelines?|Regulations?|Code))"
    r"(?:,?\s{1,3}(?P<year>\d{4}))?(?:\s{0,3}\((?P<ref>Act\s{1,3}\d{1,5})\))?"
)
_YEAR_AND_REF = re.compile(r",?\s{1,3}(?P<year>\d{4})(?:\s{0,3}\((?P<ref>Act\s{1,3}\d{1,5})\))?")

_SECTIONISH = frozenset({K.SECTION, K.NUMBERED_PARAGRAPH})

# (instrument_id, version_hint) → {normalised path → provision id} for the chosen version
Lookup = Callable[[str, str | None], Mapping[str, str] | None]


def strip_part(path: str) -> str:
    """'Part II > s.12 > (3)' → 's.12 > (3)'. A bare 'Part II' stays as it is."""
    if path.startswith("Part ") and " > " in path:
        return path.split(" > ", 1)[1]
    return path


def path_index(provisions: Sequence[Provision]) -> dict[str, str]:
    """Normalised path → provision id. Parts are indexed by their own path ('Part II')."""
    index: dict[str, str] = {}
    for p in provisions:
        index.setdefault(strip_part(p.path), p.id)
    return index


def _norm(text: str) -> str:
    return " ".join(text.split())


@dataclass(frozen=True)
class _Target:
    instrument_id: str | None
    external_ref: str | None
    version_hint: str | None
    tail_end: int  # offset (in provision text) where the reference phrase ends


class _Context:
    def __init__(self, provision: Provision, by_id: Mapping[str, Provision]) -> None:
        chain = [provision]
        current = provision
        while current.parent_id is not None and current.parent_id in by_id:
            current = by_id[current.parent_id]
            chain.append(current)
        self.chain = chain

    def nearest(self, kinds: frozenset[ProvisionKind]) -> Provision | None:
        return next((p for p in self.chain if p.kind in kinds), None)


def _parens(text: str) -> str:
    return "".join(f"({t})" for t in _PARENS.findall(text))


def _numbered_target(kw: str, item: str) -> str:
    """'6(2)(i)' → 's.6 > (2)(i)'; paragraph '4.3(a)' → 's.4 > 4.3 > (a)'; paragraph '7' →
    'para.7'."""
    number = re.match(r"\d{1,4}(?:\.\d{1,3}){0,5}", item)
    num = number.group(0) if number else item
    parens = _parens(item[len(num) :])
    parts = num.split(".")
    if len(parts) > 1:
        chain = [f"s.{parts[0]}"] + [".".join(parts[: i + 1]) for i in range(1, len(parts))]
        base = " > ".join(chain)
    elif kw.lower().startswith("paragraph"):
        base = f"para.{num}"
    else:
        base = f"s.{num}"
    return f"{base} > {parens}" if parens else base


class _Extractor:
    def __init__(
        self,
        provision: Provision,
        context: _Context,
        instrument_id: str,
        aliases: Sequence[tuple[str, str]],
    ) -> None:
        self.p = provision
        self.ctx = context
        self.instrument_id = instrument_id
        self.aliases = aliases
        self.taken: list[tuple[int, int]] = []
        self.found: list[tuple[int, int, str, _Target]] = []  # start, end, target_ref, target
        # The provision's own marker ("Paragraph 7") is not a reference to itself.
        marker = provision.text.find(provision.label, 0, len(provision.heading or "") + 200)
        if marker >= 0:
            self.taken.append((marker, marker + len(provision.label)))

    def _free(self, start: int, end: int) -> bool:
        return all(end <= s or start >= e for s, e in self.taken)

    def _tail(self, end: int) -> _Target:
        text = self.p.text
        if m := _TAIL_SELF.match(text, end):
            return _Target(self.instrument_id, None, None, m.end())
        m_of = _TAIL_OF.match(text, end)
        if m_of is None:
            return _Target(self.instrument_id, None, None, end)
        rest_start = m_of.end()
        rest = _norm(text[rest_start : rest_start + 200])
        for alias, target in self.aliases:
            if rest.lower().startswith(alias.lower()):
                # walk the raw text forward over the alias's words
                consumed = _consume_words(text, rest_start, len(alias.split()))
                hint = None
                if y := _YEAR_AND_REF.match(text, consumed):
                    hint = y.group("year")
                    consumed = y.end()
                return _Target(target, None, hint, consumed)
        if n := _INSTRUMENT_NAME.match(text, rest_start):
            ref = _norm(n.group("ref")) if n.group("ref") else None
            alias_target = dict((a.lower(), t) for a, t in self.aliases).get((ref or "").lower())
            if alias_target is not None:
                return _Target(alias_target, None, n.group("year"), n.end())
            return _Target(None, ref or _norm(n.group("name")), n.group("year"), n.end())
        return _Target(self.instrument_id, None, None, end)

    def _add(self, start: int, end: int, target_ref: str, target: _Target | None = None) -> None:
        tgt = target or self._tail(end)
        self.found.append((start, max(end, tgt.tail_end), target_ref, tgt))

    def run(self) -> None:
        text = self.p.text
        section = self.ctx.nearest(_SECTIONISH)
        subsection = self.ctx.nearest(frozenset({K.SUBSECTION}))
        sec_base = strip_part(section.path) if section else None

        for m in _P_PARA_OF_SUB.finditer(text):
            self.taken.append(m.span())
            if sec_base:
                self._add(*m.span(), f"{sec_base} > ({m.group(2)})({m.group(1)})")
        for m in _P_SUB_OF_SECTION.finditer(text):
            if self._free(*m.span()):
                self.taken.append(m.span())
                self._add(*m.span(), f"s.{m.group(2)} > ({m.group(1)})")
        for m in _P_NUMBERED.finditer(text):
            if not self._free(*m.span()):
                continue
            self.taken.append(m.span())
            target = self._tail(m.end())
            for item in _ITEM.finditer(m.group("items")):
                self._add(
                    m.start(), m.end(), _numbered_target(m.group("kw"), item.group(0)), target
                )
        for m in _P_SUBSECTION.finditer(text):
            if self._free(*m.span()):
                self.taken.append(m.span())
                if sec_base:
                    self._add(*m.span(), f"{sec_base} > ({m.group(1)}){_parens(m.group(2))}")
        for m in _P_PARA_LETTER.finditer(text):
            if self._free(*m.span()):
                self.taken.append(m.span())
                anchor = subsection or section
                if anchor is not None:
                    joiner = "" if anchor.kind is K.SUBSECTION else " > "
                    self._add(*m.span(), f"{strip_part(anchor.path)}{joiner}({m.group(1)})")
        for m in _P_PART.finditer(text):
            if self._free(*m.span()):
                self.taken.append(m.span())
                self._add(*m.span(), f"Part {m.group(1)}")


def _consume_words(text: str, start: int, words: int) -> int:
    pos = start
    for _ in range(words):
        while pos < len(text) and text[pos].isspace():
            pos += 1
        while pos < len(text) and not text[pos].isspace() and text[pos] not in ",;.()":
            pos += 1
    return pos


def _resolve(target_ref: str, index: Mapping[str, str] | None) -> str | None:
    if index is None:
        return None
    if target_ref in index:
        return index[target_ref]
    if target_ref.startswith("para."):
        return index.get("s." + target_ref[len("para.") :])
    return None


def extract_cross_references(
    provisions: Sequence[Provision],
    instrument_id: str,
    aliases: Mapping[str, str],
    lookup: Lookup,
    id_for: Callable[[str, int], str],
) -> tuple[CrossReference, ...]:
    """Find and resolve references in each provision's own text.

    `aliases` maps phrases (reference numbers, short titles) to instrument IDs; `lookup`
    returns the path index of the version a reference should resolve against.
    `id_for(provision_path, occurrence)` makes stable IDs.
    """
    by_id = {p.id: p for p in provisions}
    own_index = path_index(provisions)
    alias_list = sorted(aliases.items(), key=lambda a: -len(a[0]))
    out: list[CrossReference] = []
    counter: dict[str, int] = {}
    for p in provisions:
        ex = _Extractor(p, _Context(p, by_id), instrument_id, alias_list)
        ex.run()
        for start, end, target_ref, tgt in sorted(ex.found, key=lambda f: (f[0], f[2])):
            if tgt.instrument_id == instrument_id:
                index: Mapping[str, str] | None = own_index
            elif tgt.instrument_id is not None:
                index = lookup(tgt.instrument_id, tgt.version_hint)
            else:
                index = None
            n = counter.get(p.path, 0)
            counter[p.path] = n + 1
            out.append(
                CrossReference(
                    id=id_for(p.path, n),
                    version_id=p.version_id,
                    from_provision_id=p.id,
                    raw_text=p.text[start:end],
                    char_start=p.char_start + start,
                    char_end=p.char_start + end,
                    target_instrument_id=tgt.instrument_id,
                    external_instrument_ref=tgt.external_ref,
                    target_version_hint=tgt.version_hint,
                    target_ref=target_ref,
                    to_provision_id=_resolve(target_ref, index),
                )
            )
    return tuple(out)


def reference_targets(text: str) -> list[str]:
    """Absolute provision references in free text ('section 12(3)(b)', 'paragraph 4.2',
    'subsection (2) of section 4'), as normalised targets ('s.12 > (3)(b)'), in order of
    appearance, without duplicates. Relative forms ('subsection (2)') need a citing provision
    and are not returned. Used for direct lookup of references in search queries (M3)."""
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for m in _P_SUB_OF_SECTION.finditer(text):
        taken.append(m.span())
        found.append((m.start(), f"s.{m.group(2)} > ({m.group(1)})"))
    for m in _P_NUMBERED.finditer(text):
        if any(not (m.end() <= s or m.start() >= e) for s, e in taken):
            continue
        for item in _ITEM.finditer(m.group("items")):
            found.append((m.start() + item.start(), _numbered_target(m.group("kw"), item.group(0))))
    out: list[str] = []
    for _, target in sorted(found):
        if target not in out:
            out.append(target)
    return out
