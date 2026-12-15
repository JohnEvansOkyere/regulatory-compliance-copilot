"""Scope resolution: which units a search may see on the as-of date (RAG_DESIGN §2.1, INV-06).

Deterministic and decided before any search runs, then applied inside each index query
(INV-13: never filtered after top-k):

* versions: those `resolve_records` puts in force on the date (drafts, superseded,
  not-yet-effective, unverified, undated and unreadable versions are left out), optionally
  limited to the requested instruments. An in-force version that amends a requested one is
  kept too, since the amended words live in it;
* excluded provisions, inside in-force versions: provisions an amendment replaced (their
  amending text is served from the amending instrument instead), provisions inside a replaced
  or uncertain one, and provisions on low-quality OCR pages. Exactly the rules the agent tools'
  reader applies (`corpus_reader.effective_provision`), so search and lookup agree.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import provision_on_low_quality_page
from financial_docs_copilot.domain.retrieval import UnitStrategy
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.ports.retrieval import SearchScope
from financial_docs_copilot.services.corpus_reader import CorpusScope
from financial_docs_copilot.services.ingestion.in_force_view import Effect, amendment_effect


@dataclass(frozen=True)
class ResolvedScope:
    search: SearchScope
    corpus: CorpusScope
    needs_review: int  # versions left out because a human must decide (counts only)
    excluded_versions: int


async def resolve_scope(
    store: CorpusStore,
    corpus: CorpusScope,
    strategy: UnitStrategy,
    tenant_id: str,
    instrument_ids: Sequence[str] = (),
) -> ResolvedScope:
    resolution = corpus.resolution
    wanted = set(instrument_ids)
    in_force = [v for v in resolution.in_force if not wanted or v.instrument_id in wanted]
    amending = {a.source_version_id for v in in_force for a in v.amendments}
    in_force += [v for v in resolution.in_force if v.version_id in amending and v not in in_force]
    excluded: set[str] = set()
    for entry in in_force:
        low = corpus.low_pages.get(entry.version_id, ())
        if not (entry.amendments or entry.uncertain_amendments or low):
            continue
        provisions = await store.provisions(entry.version_id)
        for p in provisions:
            if provision_on_low_quality_page(p, low):
                excluded.add(p.id)
                continue
            effect = amendment_effect(entry, p, provisions).effect
            if effect in (Effect.REPLACED, Effect.NOT_CITABLE):
                excluded.add(p.id)
    return ResolvedScope(
        search=SearchScope(
            strategy=strategy,
            tenant_id=tenant_id,
            version_ids=frozenset(v.version_id for v in in_force),
            excluded_provision_ids=frozenset(excluded),
        ),
        corpus=corpus,
        needs_review=len(resolution.needs_review),
        excluded_versions=len(resolution.excluded),
    )
