"""Cut a stored version into retrieval units (RAG_DESIGN §1.4; the "unit" ablation axis).

* `PROVISION`: one unit per provision with substantive own text (more than its marker and
  heading). Children are separate provisions, so units never cross provisions. A provision
  over the word budget is split into consecutive pieces at word boundaries.
* `PROVISION_HEADER`: the same units, with a contextual header (instrument title, version,
  ancestor labels and headings) that is indexed but never part of the unit's text.
* `FIXED`: overlapping fixed-size word windows over the canonical text, ignoring structure: the
  baseline. Each window names every provision it overlaps; the one it overlaps most is its
  `provision_id`. Text outside every provision (front matter) is never indexed.

Unit text is always the verbatim canonical slice its offsets point at (INV-05).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import Instrument, Provision, VersionRecord
from financial_docs_copilot.domain.retrieval import RetrievalUnit, UnitStrategy
from financial_docs_copilot.services.ingestion.crossrefs import strip_part
from financial_docs_copilot.services.retrieval.tokens import terms, word_spans


@dataclass(frozen=True)
class UnitBudget:
    provision_words: int = 256  # split a provision's own text above this
    window_words: int = 128  # FIXED window size
    window_overlap: int = 32  # FIXED overlap between consecutive windows


def _unit_id(strategy: UnitStrategy, version_id: str, anchor: str, part: int) -> str:
    raw = f"{strategy.value}|{version_id}|{anchor}|{part}"
    return "u-" + hashlib.sha256(raw.encode()).hexdigest()[:24]


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def substantive(p: Provision) -> bool:
    """Own text says more than the provision's marker and heading ('4.2 Risk assessment',
    'PART II LICENSING' and 'Application 1.' are headings, not content)."""
    rest = p.text
    for piece in (p.label, p.heading or ""):
        if piece:
            rest = rest.replace(piece, " ", 1)
    return len(terms(rest)) >= 2


def breadcrumb(p: Provision, by_id: dict[str, Provision]) -> tuple[str, ...]:
    """Ancestor labels and headings, outermost first, e.g. ('PART II LICENSING', '3.
    Licence requirement', '(2)')."""
    chain: list[str] = []
    seen: set[str] = set()
    current = by_id.get(p.parent_id) if p.parent_id else None
    while current is not None and current.id not in seen:
        seen.add(current.id)
        label = " ".join(current.label.split())
        heading = " ".join((current.heading or "").split())
        chain.append(f"{label} {heading}".strip())
        current = by_id.get(current.parent_id) if current.parent_id else None
    return tuple(reversed(chain))


def contextual_header(
    instrument: Instrument, record: VersionRecord, p: Provision, by_id: dict[str, Provision]
) -> str:
    own = " ".join(f"{p.label} {p.heading or ''}".split())
    trail = " > ".join([*breadcrumb(p, by_id), own])
    return f"{instrument.title} ({record.metadata.version_label}) | {trail}"


def _pieces(text: str, start: int, budget: int) -> list[tuple[int, int]]:
    """Split [start, start+len(text)) into consecutive pieces of at most `budget` words."""
    spans = list(word_spans(text))
    if len(spans) <= budget:
        return [(start, start + len(text))]
    out: list[tuple[int, int]] = []
    for i in range(0, len(spans), budget):
        chunk = spans[i : i + budget]
        piece_start = 0 if i == 0 else chunk[0][0]
        piece_end = len(text) if i + budget >= len(spans) else spans[i + budget][0]
        out.append((start + piece_start, start + piece_end))
    return out


def provision_units(
    instrument: Instrument,
    record: VersionRecord,
    provisions: Sequence[Provision],
    canonical: str,
    *,
    header: bool,
    budget: UnitBudget | None = None,
) -> list[RetrievalUnit]:
    budget = budget or UnitBudget()
    strategy = UnitStrategy.PROVISION_HEADER if header else UnitStrategy.PROVISION
    by_id = {p.id: p for p in provisions}
    units: list[RetrievalUnit] = []
    for p in provisions:
        if not substantive(p):
            continue
        own = canonical[p.char_start : p.char_end]
        head = contextual_header(instrument, record, p, by_id) if header else None
        for part, (start, end) in enumerate(_pieces(own, p.char_start, budget.provision_words)):
            text = canonical[start:end]
            units.append(
                RetrievalUnit(
                    id=_unit_id(strategy, record.id, p.id, part),
                    strategy=strategy,
                    instrument_id=instrument.id,
                    version_id=record.id,
                    provision_id=p.id,
                    provision_ids=(p.id,),
                    path=p.path,
                    ref_path=strip_part(p.path),
                    page=p.page_start,  # a split piece cites where its provision starts
                    char_start=start,
                    char_end=end,
                    part=part,
                    text=text,
                    header=head,
                    content_hash=_hash(text),
                )
            )
    return units


def fixed_units(
    instrument: Instrument,
    record: VersionRecord,
    provisions: Sequence[Provision],
    canonical: str,
    budget: UnitBudget | None = None,
) -> list[RetrievalUnit]:
    budget = budget or UnitBudget()
    if not provisions:
        return []
    body_start = min(p.char_start for p in provisions)
    body_end = max(p.subtree_char_end for p in provisions)
    spans = list(word_spans(canonical[body_start:body_end]))
    stride = max(1, budget.window_words - budget.window_overlap)
    own_spans = sorted(((p.char_start, p.char_end, p) for p in provisions), key=lambda t: t[0])
    units: list[RetrievalUnit] = []
    for part, i in enumerate(range(0, max(1, len(spans)), stride)):
        window = spans[i : i + budget.window_words]
        if not window:
            break
        start, end = body_start + window[0][0], body_start + window[-1][1]
        overlaps = [
            (min(end, e) - max(start, s), p) for s, e, p in own_spans if s < end and e > start
        ]
        overlaps = [(n, p) for n, p in overlaps if n > 0]
        if not overlaps:
            continue
        primary = max(overlaps, key=lambda t: (t[0], -t[1].char_start))[1]
        text = canonical[start:end]
        units.append(
            RetrievalUnit(
                id=_unit_id(UnitStrategy.FIXED, record.id, str(start), part),
                strategy=UnitStrategy.FIXED,
                instrument_id=instrument.id,
                version_id=record.id,
                provision_id=primary.id,
                provision_ids=tuple(p.id for _, p in overlaps),
                path=primary.path,
                ref_path=strip_part(primary.path),
                page=primary.page_start,
                char_start=start,
                char_end=end,
                part=part,
                text=text,
                header=None,
                content_hash=_hash(text),
            )
        )
        if i + budget.window_words >= len(spans):
            break
    return units


def build_units(
    strategy: UnitStrategy,
    instrument: Instrument,
    record: VersionRecord,
    provisions: Sequence[Provision],
    canonical: str,
    budget: UnitBudget | None = None,
) -> list[RetrievalUnit]:
    if strategy is UnitStrategy.FIXED:
        return fixed_units(instrument, record, provisions, canonical, budget)
    return provision_units(
        instrument,
        record,
        provisions,
        canonical,
        header=strategy is UnitStrategy.PROVISION_HEADER,
        budget=budget,
    )
