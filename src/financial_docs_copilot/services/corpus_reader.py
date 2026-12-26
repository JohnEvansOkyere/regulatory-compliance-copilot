"""`CorpusReader` over the ingested knowledge store (M2): what the agent tools read.

Visibility is decided only by `resolve_in_force` on the run's as-of date (INV-06):

* a provision is visible only if its version is in force on that date;
* an amended provision is returned with the *amending* text and IDs, so a citation names the
  words that actually applied (INV-05, INV-08);
* a provision whose amendment is uncertain (unknown date, unverified source) is not returned:
  it can't be cited until a human resolves it (ADR-007);
* a provision inside a replaced or uncertain provision is not returned, and one that *contains*
  an amended part is returned with only its own words (`in_force_view.amendment_effect`);
* a version whose stored text can't be read is not in force (`resolve_records`), and a
  provision on a low-quality OCR page is not returned: its words may be misread (RAG S1).

The same rules apply to definitions, cross-references and ancestors, so no tool path serves
superseded text.

Provision text is the full text of the provision including its sub-provisions (or only its own
text, see above), sliced from the version's canonical text, so `char_start`/`char_end` always
slice back exactly.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from financial_docs_copilot.domain.corpus import Provision, provision_on_low_quality_page
from financial_docs_copilot.domain.versioning import InForceResolution, resolve_records
from financial_docs_copilot.ports.corpus_reader import (
    DefinitionView,
    ProvisionRef,
    ProvisionView,
    ReferenceView,
    SearchHitView,
)
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.services.ingestion.crossrefs import strip_part
from financial_docs_copilot.services.ingestion.in_force_view import Effect, amendment_effect

_WORD = re.compile(r"[a-z0-9]{3,}")


@dataclass(frozen=True)
class EffectiveText:
    provision: Provision  # the provision whose text applies
    full: bool  # serve the whole subtree (False: own text only)
    replaced: bool  # the amending provision stands in for the requested one


@dataclass(frozen=True)
class CorpusScope:
    """What applies on one as-of date: the resolution plus per-version page quality."""

    resolution: InForceResolution
    instrument_of: dict[str, str]  # version ID → instrument ID
    low_pages: dict[str, tuple[int, ...]]  # version ID → low-quality page numbers


async def corpus_scope(store: CorpusStore, as_of: date) -> CorpusScope:
    records = await store.list_versions()
    return CorpusScope(
        resolution=resolve_records(records, as_of),
        instrument_of={r.id: r.instrument_id for r in records},
        low_pages={r.id: r.low_quality_pages for r in records if r.low_quality_pages},
    )


async def effective_provision(
    store: CorpusStore,
    p: Provision,
    scope: CorpusScope,
    cache: dict[str, Sequence[Provision]] | None = None,
) -> EffectiveText | None:
    """What applies in place of `p` on the scope's date, or None if nothing citable."""
    resolution = scope.resolution
    entry = next((v for v in resolution.in_force if v.version_id == p.version_id), None)
    if entry is None:
        return None
    if provision_on_low_quality_page(p, scope.low_pages.get(p.version_id, ())):
        return None
    cache = {} if cache is None else cache

    async def provisions(version_id: str) -> Sequence[Provision]:
        if version_id not in cache:
            cache[version_id] = await store.provisions(version_id)
        return cache[version_id]

    effect = amendment_effect(entry, p, await provisions(p.version_id))
    if effect.effect is Effect.NOT_CITABLE:
        return None
    if effect.effect is Effect.UNCHANGED:
        return EffectiveText(p, full=True, replaced=False)
    if effect.effect is Effect.OWN_TEXT_ONLY:
        return EffectiveText(p, full=False, replaced=False)
    latest = effect.amendment
    if latest is None:  # REPLACED always carries its amendment
        return None
    source_key = strip_part(latest.source_path)
    for candidate in await provisions(latest.source_version_id):
        if strip_part(candidate.path) == source_key:
            low = scope.low_pages.get(candidate.version_id, ())
            if provision_on_low_quality_page(candidate, low):
                return None
            return EffectiveText(candidate, full=True, replaced=True)
    return None  # amending text missing: not citable


class KnowledgeCorpusReader:
    def __init__(self, store: CorpusStore) -> None:
        self._store = store

    async def _resolution(self, as_of: date) -> CorpusScope:
        return await corpus_scope(self._store, as_of)

    async def _view(self, e: EffectiveText, instrument_id: str) -> ProvisionView | None:
        p = e.provision
        canonical = await self._store.canonical_text(p.version_id)
        if canonical is None:
            return None
        end = p.subtree_char_end if e.full else p.char_end
        return ProvisionView(
            provision_id=p.id,
            instrument_id=instrument_id,
            version_id=p.version_id,
            path=p.path,
            heading=p.heading,
            text=canonical[p.char_start : end],
            page=p.page_start,
            char_start=p.char_start,
            char_end=end,
        )

    async def _effective(
        self,
        p: Provision,
        scope: CorpusScope,
        cache: dict[str, Sequence[Provision]] | None = None,
    ) -> EffectiveText | None:
        return await effective_provision(self._store, p, scope, cache)

    async def provision(self, provision_id: str, as_of: date) -> ProvisionView | None:
        p = await self._store.get_provision(provision_id)
        if p is None:
            return None
        scope = await self._resolution(as_of)
        effective = await self._effective(p, scope)
        if effective is None:
            return None
        return await self._view(effective, scope.instrument_of[effective.provision.version_id])

    async def ancestors(self, provision_id: str, as_of: date) -> Sequence[ProvisionRef]:
        p = await self._store.get_provision(provision_id)
        if p is None:
            return ()
        scope = await self._resolution(as_of)
        if await self._effective(p, scope) is None:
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
        scope = await self._resolution(as_of)
        version_ids = [
            v.version_id
            for v in scope.resolution.in_force
            if instrument_id is None or v.instrument_id == instrument_id
        ]
        cache: dict[str, Sequence[Provision]] = {}
        out: list[DefinitionView] = []
        for d in await self._store.definitions(version_ids, term):
            # A definition is served only from a provision that applies unchanged and in full:
            # an amended, superseded or uncertain definition clause is never cited (INV-08).
            p = await self._store.get_provision(d.provision_id)
            effective = None if p is None else await self._effective(p, scope, cache)
            if effective is not None and effective.full and not effective.replaced:
                out.append(DefinitionView(d.term, d.provision_id, d.text))
        return out

    async def cross_references(self, provision_id: str, as_of: date) -> Sequence[ReferenceView]:
        p = await self._store.get_provision(provision_id)
        if p is None:
            return ()
        scope = await self._resolution(as_of)
        effective = await self._effective(p, scope)
        if effective is None:
            return ()
        # An amended provision's references are the amending text's references.
        refs = await self._store.cross_references_from(effective.provision.id)
        cache: dict[str, Sequence[Provision]] = {}
        out: list[ReferenceView] = []
        for r in refs:
            raw = " ".join(r.raw_text.split())
            target = await self._target_on(r.to_provision_id if r.resolved else None, scope, cache)
            out.append(ReferenceView(raw, target, target is not None))
        return out

    async def _target_on(
        self,
        target_id: str | None,
        scope: CorpusScope,
        cache: dict[str, Sequence[Provision]],
    ) -> str | None:
        """The provision a reference leads to on the scope's date (M2 review RAG S3): the target
        itself, the provision that amended it, or None when nothing citable applies then (the
        target's version isn't in force, its amendment is uncertain, or its page is unreadable).
        A target resolved at ingest is never reported as resolved without this check."""
        if target_id is None:
            return None
        target = await self._store.get_provision(target_id)
        if target is None:
            return None
        effective = await self._effective(target, scope, cache)
        return None if effective is None else effective.provision.id

    async def search(
        self, query: str, instrument_ids: Sequence[str], top_k: int, as_of: date
    ) -> Sequence[SearchHitView]:
        """Keyword overlap on each provision's own text: a stand-in until M3 hybrid retrieval."""
        scope = await self._resolution(as_of)
        version_ids = [
            v.version_id
            for v in scope.resolution.in_force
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
        cache: dict[str, Sequence[Provision]] = {}
        hits: list[SearchHitView] = []
        for _, _, p in scored:
            effective = await self._effective(p, scope, cache)
            if effective is None:
                continue
            view = await self._view(effective, scope.instrument_of[effective.provision.version_id])
            if view is not None and all(
                h.provision.provision_id != view.provision_id for h in hits
            ):
                hits.append(SearchHitView(view, rank=len(hits) + 1))
            if len(hits) >= top_k:
                break
        return hits
