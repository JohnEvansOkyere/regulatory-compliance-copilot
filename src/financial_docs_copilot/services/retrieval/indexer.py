"""Build retrieval units for stored versions and add them to the index (RAG_DESIGN §1.4-1.5).

Every readable current version is indexed, in force or not: scope is decided per search
(as-of date), never at indexing time. Indexing is idempotent per (version, strategy,
embedding model), so it can run after every sync and before searches.
"""

from __future__ import annotations

from financial_docs_copilot.domain.corpus import current_versions, ingestion_issue
from financial_docs_copilot.domain.retrieval import UnitStrategy
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.ports.retrieval import Embeddings, RetrievalIndex
from financial_docs_copilot.services.retrieval.units import UnitBudget, build_units

EMBED_BATCH = 64


class RetrievalIndexer:
    def __init__(
        self,
        store: CorpusStore,
        index: RetrievalIndex,
        embeddings: Embeddings | None,
        budget: UnitBudget | None = None,
    ) -> None:
        self._store = store
        self._index = index
        self._embeddings = embeddings
        self._budget = budget or UnitBudget()

    async def ensure_indexed(self, strategy: UnitStrategy) -> int:
        """Index versions not yet indexed for `strategy`. Returns the number of units added."""
        model = self._embeddings.model_id if self._embeddings else None
        done = await self._index.indexed_versions(strategy, model)
        instruments = {i.id: i for i in await self._store.list_instruments()}
        added = 0
        for record in current_versions(await self._store.list_versions()):
            if record.id in done or ingestion_issue(record) is not None:
                continue
            instrument = instruments.get(record.instrument_id)
            canonical = await self._store.canonical_text(record.id)
            if instrument is None or canonical is None:
                continue
            provisions = await self._store.provisions(record.id)
            units = build_units(strategy, instrument, record, provisions, canonical, self._budget)
            if not units:
                continue
            vectors: list[list[float]] | None = None
            if self._embeddings is not None:
                vectors = []
                for i in range(0, len(units), EMBED_BATCH):
                    batch = [u.index_text for u in units[i : i + EMBED_BATCH]]
                    vectors.extend(await self._embeddings.embed_documents(batch))
            await self._index.add(units, vectors, model)
            added += len(units)
        return added
