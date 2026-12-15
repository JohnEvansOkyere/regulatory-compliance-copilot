"""Definition extraction, rule-based (M2-AT2): `"term" means|includes|has the meaning …`.

The scope comes from the nearest "In this section/Part/…" or "For the purposes of this …"
phrase in the provision (before the term) or its ancestors. "In this Act/Directive/…" or no
phrase means the whole instrument. A definition's text runs to the next definition in the same
provision, or the end of the provision's own text.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from financial_docs_copilot.domain.corpus import Definition, Provision, ProvisionKind

K = ProvisionKind

_DEF_RE = re.compile(
    r"[“\"]([^”\"\n]{1,80}?)[”\"]\s{1,5}(?:means|includes|has\s{1,5}the\s{1,5}(?:same\s{1,5})?meaning)\b"
)
_SCOPE_RE = re.compile(
    r"\b(?:In|For\s{1,5}the\s{1,5}purposes?\s{1,5}of)\s{1,5}this\s{1,5}"
    r"(section|subsection|Part|paragraph|Act|Directive|Notice|Guideline|Regulations?|Circular)\b"
)
_UNIT_KINDS: dict[str, frozenset[ProvisionKind]] = {
    "section": frozenset({K.SECTION, K.NUMBERED_PARAGRAPH}),
    "subsection": frozenset({K.SUBSECTION}),
    "Part": frozenset({K.PART}),
    "paragraph": frozenset({K.NUMBERED_PARAGRAPH, K.CLAUSE, K.PARAGRAPH}),
}


def _ancestors(p: Provision, by_id: dict[str, Provision]) -> list[Provision]:
    out: list[Provision] = []
    current = p
    while current.parent_id is not None and current.parent_id in by_id:
        current = by_id[current.parent_id]
        out.append(current)
    return out


def _scope_for(p: Provision, before: str, by_id: dict[str, Provision]) -> str | None:
    chain = [p, *_ancestors(p, by_id)]
    texts = [before] + [a.text for a in chain[1:]]
    for text in texts:
        found = list(_SCOPE_RE.finditer(text))
        if not found:
            continue
        unit = found[-1].group(1)
        kinds = _UNIT_KINDS.get(unit)
        if kinds is None:
            return None  # "In this Act" etc.: whole instrument
        for node in chain:
            if node.kind in kinds:
                return node.id
        return None
    return None


def extract_definitions(
    provisions: Sequence[Provision], id_for: Callable[[str, str, int], str]
) -> tuple[Definition, ...]:
    """`id_for(provision_path, term, occurrence)` makes stable IDs."""
    by_id = {p.id: p for p in provisions}
    out: list[Definition] = []
    seen: dict[tuple[str, str], int] = {}
    for p in provisions:
        matches = list(_DEF_RE.finditer(p.text))
        for idx, m in enumerate(matches):
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(p.text)
            body = p.text[m.start() : end].rstrip()
            term = " ".join(m.group(1).split())
            key = (p.path, term)
            occurrence = seen.get(key, 0)
            seen[key] = occurrence + 1
            out.append(
                Definition(
                    id=id_for(p.path, term, occurrence),
                    version_id=p.version_id,
                    term=term,
                    provision_id=p.id,
                    scope_provision_id=_scope_for(p, p.text[: m.start()], by_id),
                    text=body,
                    char_start=p.char_start + m.start(),
                    char_end=p.char_start + m.start() + len(body),
                )
            )
    return tuple(out)
