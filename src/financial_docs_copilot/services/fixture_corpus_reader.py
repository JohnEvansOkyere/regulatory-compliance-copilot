"""`CorpusReader` over the M1 JSON fixtures (behaviour unchanged from M1).

Used by graph tests and the `CORPUS_SOURCE=fixtures` demo mode, whose obligations, diffs and
scripted runs refer to fixture provision IDs. Fixture records carry explicit `in_force_from` /
`in_force_to` dates.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date

from pydantic import JsonValue

from financial_docs_copilot.ports.corpus_reader import (
    DefinitionView,
    ProvisionRef,
    ProvisionView,
    ReferenceView,
    SearchHitView,
)
from financial_docs_copilot.ports.fixtures import FixtureSource

Record = Mapping[str, JsonValue]
_WORD = re.compile(r"[a-z0-9]{3,}")


def in_force(record: Record, as_of: date) -> bool:
    """`in_force_from <= as_of < in_force_to` (open-ended when `in_force_to` is null)."""
    start = record.get("in_force_from")
    end = record.get("in_force_to")
    if not isinstance(start, str) or date.fromisoformat(start) > as_of:
        return False
    return not (isinstance(end, str) and as_of >= date.fromisoformat(end))


def _str(record: Record, key: str) -> str:
    return str(record.get(key, ""))


def _opt(record: Record, key: str) -> str | None:
    value = record.get(key)
    return value if isinstance(value, str) else None


def _int(record: Record, key: str) -> int:
    value = record.get(key)
    return value if isinstance(value, int) else 0


def _view(record: Record) -> ProvisionView:
    page = record.get("page")
    return ProvisionView(
        provision_id=_str(record, "provision_id"),
        instrument_id=_str(record, "instrument_id"),
        version_id=_str(record, "version_id"),
        path=_str(record, "path"),
        heading=_opt(record, "heading"),
        text=_str(record, "text"),
        page=page if isinstance(page, int) else None,
        char_start=_int(record, "char_start"),
        char_end=_int(record, "char_end"),
    )


class FixtureCorpusReader:
    def __init__(self, fixtures: FixtureSource) -> None:
        self._fixtures = fixtures

    def _provisions(self, as_of: date) -> list[Record]:
        return [p for p in self._fixtures.public("provisions") if in_force(p, as_of)]

    def _by_id(self, records: Sequence[Record], provision_id: str) -> Record | None:
        return next((r for r in records if r.get("provision_id") == provision_id), None)

    async def provision(self, provision_id: str, as_of: date) -> ProvisionView | None:
        record = self._by_id(self._provisions(as_of), provision_id)
        return _view(record) if record else None

    async def ancestors(self, provision_id: str, as_of: date) -> Sequence[ProvisionRef]:
        provisions = self._provisions(as_of)
        out: list[ProvisionRef] = []
        seen: set[str] = set()
        current = self._by_id(provisions, provision_id)
        while current is not None:
            parent_id = current.get("parent_id")
            if not isinstance(parent_id, str) or parent_id in seen:
                break
            seen.add(parent_id)
            current = self._by_id(provisions, parent_id)
            if current is not None:
                out.append(
                    ProvisionRef(
                        _str(current, "provision_id"),
                        _str(current, "path"),
                        _opt(current, "heading"),
                    )
                )
        return out

    async def definitions(
        self, term: str, instrument_id: str | None, as_of: date
    ) -> Sequence[DefinitionView]:
        return [
            DefinitionView(_str(r, "term"), _str(r, "provision_id"), _str(r, "text"))
            for r in self._fixtures.public("definitions")
            if _str(r, "term").lower() == term.lower()
            and (instrument_id is None or r.get("instrument_id") == instrument_id)
        ]

    async def cross_references(self, provision_id: str, as_of: date) -> Sequence[ReferenceView]:
        out: list[ReferenceView] = []
        for r in self._fixtures.public("cross_references"):
            if r.get("from_provision_id") != provision_id:
                continue
            resolved = r.get("resolved")
            out.append(
                ReferenceView(
                    _str(r, "raw_text"),
                    _opt(r, "to_provision_id"),
                    resolved if isinstance(resolved, bool) else False,
                )
            )
        return out

    async def search(
        self, query: str, instrument_ids: Sequence[str], top_k: int, as_of: date
    ) -> Sequence[SearchHitView]:
        candidates = [
            p
            for p in self._provisions(as_of)
            if not instrument_ids or p.get("instrument_id") in instrument_ids
        ]
        terms = set(_WORD.findall(query.lower()))
        scored = []
        for position, record in enumerate(candidates):
            overlap = len(terms & set(_WORD.findall(_str(record, "text").lower())))
            if overlap:
                scored.append((-overlap, position, record))
        scored.sort(key=lambda item: (item[0], item[1]))
        return [
            SearchHitView(_view(record), rank)
            for rank, (_, _, record) in enumerate(scored[:top_k], start=1)
        ]
