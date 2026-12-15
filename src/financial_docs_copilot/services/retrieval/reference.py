"""Direct provision-reference lookup (RAG_DESIGN §2.2): "section 12(3)(b) of the Act" goes
straight to that provision instead of relying on keyword or vector similarity.

The instrument is identified only when the query says which one, never guessed (INV-04):

* an alias of an in-scope instrument (its reference number, e.g. "Act 930", or its short
  title, e.g. "Know Your Customer Directive"), or
* a generic name ("the Act", "this Directive") when exactly one in-scope instrument has that
  type.

When the instrument is identified, the referenced provisions are placed first. When it isn't
(two instruments both have a "section 4"), the matches are not forced to the top: they become
one more ranked list in the fusion, so they are boosted but other evidence still counts.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import Instrument, InstrumentType
from financial_docs_copilot.services.ingestion.crossrefs import reference_targets

_ABBREVIATIONS = (
    (re.compile(r"\b(?:ss?|secs?|sect)\.?\s?(?=\d)", re.IGNORECASE), "section "),
    (re.compile(r"\bparas?\.?\s?(?=\d)", re.IGNORECASE), "paragraph "),
    (re.compile(r"\bregs?\.?\s?(?=\d)", re.IGNORECASE), "regulation "),
)
_TRAILING_YEAR = re.compile(r",?\s*\d{4}\s*$")
_TRAILING_REF = re.compile(r"\s*\((?:Act|L\.I\.|LI)\s*[\d.]+\)\s*$", re.IGNORECASE)

_GENERIC: Mapping[str, InstrumentType] = {
    "act": InstrumentType.ACT,
    "directive": InstrumentType.DIRECTIVE,
    "notice": InstrumentType.NOTICE,
    "guideline": InstrumentType.GUIDELINE,
    "guidelines": InstrumentType.GUIDELINE,
    "circular": InstrumentType.CIRCULAR,
    "regulations": InstrumentType.REGULATION,
}


@dataclass(frozen=True)
class ParsedReference:
    targets: tuple[str, ...]  # normalised paths, e.g. ('s.12 > (3)(b)',)
    instrument_ids: tuple[str, ...]  # instruments the query names (empty: not identified)


def normalise_abbreviations(query: str) -> str:
    """'s. 12(3)(b)' → 'section 12(3)(b)', 'para 4.2' → 'paragraph 4.2'."""
    for pattern, replacement in _ABBREVIATIONS:
        query = pattern.sub(replacement, query)
    return query


def instrument_aliases(instruments: Sequence[Instrument]) -> dict[str, str]:
    """Phrase → instrument ID: reference numbers and short titles. A phrase that names two
    instruments is dropped (never guessed)."""
    claims: dict[str, set[str]] = {}
    for inst in instruments:
        names = {inst.title.strip().strip('"')}
        short = _TRAILING_YEAR.sub("", _TRAILING_REF.sub("", inst.title)).strip().strip('"')
        if len(short.split()) >= 2:
            names.add(short)
        if inst.reference_no:
            names.add(" ".join(inst.reference_no.split()))
        for name in names:
            claims.setdefault(name.lower(), set()).add(inst.id)
    return {name: next(iter(ids)) for name, ids in claims.items() if len(ids) == 1}


def _named_instruments(query: str, instruments: Sequence[Instrument]) -> tuple[str, ...]:
    lowered = query.lower()
    named: list[str] = []
    aliases = sorted(instrument_aliases(instruments).items(), key=lambda a: -len(a[0]))
    for alias, instrument_id in aliases:
        pattern = rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])"
        if instrument_id not in named and re.search(pattern, lowered):
            named.append(instrument_id)
    if named:
        return tuple(named)
    for word, kind in _GENERIC.items():
        if re.search(rf"\b(?:the|this)\s+{word}\b", lowered):
            of_kind = [i.id for i in instruments if i.instrument_type is kind]
            if len(of_kind) == 1:
                return (of_kind[0],)
    return ()


def parse_reference(query: str, instruments: Sequence[Instrument]) -> ParsedReference | None:
    """The provision references in `query`, or None if it cites none. `instruments` are the
    instruments in scope."""
    targets = reference_targets(normalise_abbreviations(query))
    if not targets:
        return None
    return ParsedReference(tuple(targets), _named_instruments(query, instruments))
