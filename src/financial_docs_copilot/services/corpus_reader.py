"""`CorpusReader` over the ingested knowledge store (M2): what the agent tools read.

Visibility is decided only by `resolve_in_force` on the run's as-of date (INV-06):

* a provision is visible only if its version is in force on that date;
* an amended provision is returned with the *amending* text and IDs, so a citation names the
  words that actually applied (INV-05, INV-08);
* a provision whose amendment is uncertain (unknown date, unverified source) is not returned:
  it can't be cited until a human resolves it (ADR-007).

Provision text is the full text of the provision including its sub-provisions, sliced from the
version's canonical text, so `char_start`/`char_end` always slice back exactly.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from financial_docs_copilot.domain.corpus import Provision, build_catalogue
from financial_docs_copilot.domain.versioning import InForceResolution, resolve_in_force
from financial_docs_copilot.ports.corpus_reader import (
    DefinitionView,
    ProvisionRef,
    ProvisionView,
    ReferenceView,
    SearchHitView,
)
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.services.ingestion.crossrefs import strip_part

_WORD = re.compile(r"[a-z0-9]{3,}")


class KnowledgeCorpusReader:
    def __init__(self, store: CorpusStore) -> None:
        self._store = store

    async def _resolution(self, as_of: date) -> tuple[InForceResolution, dict[str, str]]:
        records = await self._store.list_versions()
        versions, relations = build_catalogue(records)
        resolution = resolve_in_force(
            versions, relations, {v.instrument_id for v in versions}, as_of
        )
        instrument_of = {r.id: r.instrument_id for r in records}
        return resolution, instrument_of

    async def _view(self, p: Provision, instrument_id: str) -> ProvisionView | None:
        canonical = await self._store.canonical_text(p.version_id)
        if canonical is None:
            return None
        return ProvisionView(
            provision_id=p.id,
            instrument_id=instrument_id,
            version_id=p.version_id,
            path=p.path,
            heading=p.heading,
            text=canonical[p.char_start : p.subtree_char_end],
            page=p.page_start,
            char_start=p.char_start,
            char_end=p.subtree_char_end,
        )

    async def _effective(self, p: Provision, resolution: InForceResolution) -> Provision | None:
        entry = next((v for v in resolution.in_force if v.version_id == p.version_id), None)
        if entry is None:
            return None
        key = strip_part(p.path)
        for unsure in entry.uncertain_amendments:
            if not unsure.target_paths or key in {strip_part(t) for t in unsure.target_paths}:
                return None
        applied = [a for a in entry.amendments if strip_part(a.target_path) == key]
        if not applied:
            return p
        latest = max(applied, key=lambda a: a.effective_on)
        source_key = strip_part(latest.source_path)
        for candidate in await self._store.provisions(latest.source_version_id):
            if strip_part(candidate.path) == source_key:
                return candidate
        return None  # amending text missing: not citable

    async def provision(self, provision_id: str, as_of: date) -> ProvisionView | None:
        p = await self._store.get_provision(provision_id)
        if p is None:
            return None
        resolution, instrument_of = await self._resolution(as_of)
        effective = await self._effective(p, resolution)
        if effective is None:
            return None
        return await self._view(effective, instrument_of[effective.version_id])

    async def ancestors(self, provision_id: str, as_of: date) -> Sequence[ProvisionRef]:
        p = await self._store.get_provision(provision_id)
        if p is None:
            return ()
        resolution, _ = await self._resolution(as_of)
        if p.version_id not in resolution.version_ids():
            return ()
        out: list[ProvisionRef] = []
        seen: set[str] = set()
        current = p
        while current.parent_id is not None and current.parent_id not in seen:
            seen.add(current.parent_id)
            parent = await self._store.get_provision(current.parent_id)
            if parent is None:
                break
            out.append(ProvisionRef(parent.id, parent.path, parent.heading))
            current = parent
        return out

    async def definitions(
        self, term: str, instrument_id: str | None, as_of: date
    ) -> Sequence[DefinitionView]:
        resolution, _ = await self._resolution(as_of)
        version_ids = [
            v.version_id
            for v in resolution.in_force
            if instrument_id is None or v.instrument_id == instrument_id
        ]
        found = await self._store.definitions(version_ids, term)
        return [DefinitionView(d.term, d.provision_id, d.text) for d in found]

    async def cross_references(self, provision_id: str, as_of: date) -> Sequence[ReferenceView]:
        p = await self._store.get_provision(provision_id)
        if p is None:
            return ()
        resolution, _ = await self._resolution(as_of)
        if p.version_id not in resolution.version_ids():
            return ()
        refs = await self._store.cross_references_from(provision_id)
        return [
            ReferenceView(" ".join(r.raw_text.split()), r.to_provision_id, r.resolved) for r in refs
        ]

    async def search(
        self, query: str, instrument_ids: Sequence[str], top_k: int, as_of: date
    ) -> Sequence[SearchHitView]:
        """Keyword overlap on each provision's own text: a stand-in until M3 hybrid retrieval."""
        resolution, instrument_of = await self._resolution(as_of)
        version_ids = [
            v.version_id
            for v in resolution.in_force
            if not instrument_ids or v.instrument_id in instrument_ids
        ]
        terms = set(_WORD.findall(query.lower()))
        if not terms:
            return ()
        scored: list[tuple[int, int, Provision]] = []
        for position, p in enumerate(await self._store.provisions_in(version_ids)):
            overlap = len(terms & set(_WORD.findall(p.text.lower())))
            if overlap:
                scored.append((-overlap, position, p))
        scored.sort(key=lambda s: (s[0], s[1]))
        hits: list[SearchHitView] = []
        for _, _, p in scored:
            effective = await self._effective(p, resolution)
            if effective is None:
                continue
            view = await self._view(effective, instrument_of[effective.version_id])
            if view is not None and all(
                h.provision.provision_id != view.provision_id for h in hits
            ):
                hits.append(SearchHitView(view, rank=len(hits) + 1))
            if len(hits) >= top_k:
                break
        return hits
