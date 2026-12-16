"""The retrieval pipeline (RAG_DESIGN §2; M3): scope → reference lookup → expansion →
lexical + dense → RRF → optional rerank → context expansion → evidence + trace.

Retrieval never writes an answer. Scores order results and are never confidence (INV-09).
The trace keeps IDs, counts and timings, and the query's hash instead of its text (INV-15).
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace

from financial_docs_copilot.core.ids import IdGenerator
from financial_docs_copilot.domain.retrieval import (
    ExpansionKind,
    RetrievalConfig,
    RetrievalRequest,
    RetrievalResult,
    RetrievalTrace,
    RetrievalUnit,
    RetrievedEvidence,
    RetrieverKind,
    StageTrace,
    within_reference,
)
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.ports.retrieval import (
    Embeddings,
    Reranker,
    RetrievalIndex,
    RetrievalTraceStore,
)
from financial_docs_copilot.services.corpus_reader import corpus_scope
from financial_docs_copilot.services.retrieval.context import ContextBuilder
from financial_docs_copilot.services.retrieval.expansion import EMPTY_GLOSSARY, Glossary
from financial_docs_copilot.services.retrieval.fusion import rrf
from financial_docs_copilot.services.retrieval.indexer import RetrievalIndexer
from financial_docs_copilot.services.retrieval.reference import parse_reference
from financial_docs_copilot.services.retrieval.scope import resolve_scope


class RetrievalConfigError(ValueError):
    """The requested configuration needs a component that isn't configured."""


@dataclass
class _Timer:
    started: float

    @classmethod
    def start(cls) -> _Timer:
        return cls(time.perf_counter())

    def ms(self) -> float:
        return round((time.perf_counter() - self.started) * 1000, 3)


class RetrievalService:
    def __init__(
        self,
        store: CorpusStore,
        index: RetrievalIndex,
        ids: IdGenerator,
        *,
        embeddings: Embeddings | None = None,
        reranker: Reranker | None = None,
        glossary: Glossary = EMPTY_GLOSSARY,
        traces: RetrievalTraceStore | None = None,
    ) -> None:
        self._traces = traces
        self._store = store
        self._index = index
        self._ids = ids
        self._embeddings = embeddings
        self._reranker = reranker
        self._glossary = glossary
        self._indexer = RetrievalIndexer(store, index, embeddings)

    @property
    def indexer(self) -> RetrievalIndexer:
        return self._indexer

    def default_config(self, top_k: int = 10) -> RetrievalConfig:
        """Hybrid when an embeddings model is configured (else keyword only), reranked when a
        reranker is configured. Used by the API and the agent tool."""
        return RetrievalConfig(
            retriever=RetrieverKind.HYBRID if self._embeddings else RetrieverKind.LEXICAL,
            rerank=self._reranker is not None,
            top_k=top_k,
        )

    def _check(self, request: RetrievalRequest) -> None:
        config = request.config
        if config.retriever is not RetrieverKind.LEXICAL and self._embeddings is None:
            msg = f"retriever '{config.retriever}' needs an embeddings model"
            raise RetrievalConfigError(msg)
        if config.rerank and self._reranker is None:
            msg = "rerank needs a reranker"
            raise RetrievalConfigError(msg)

    async def search(self, request: RetrievalRequest) -> RetrievalResult:
        self._check(request)
        config = request.config
        total = _Timer.start()
        trace_id = f"rt-{self._ids.new_id()}"
        stages: list[StageTrace] = []

        # 1. scope: in-force versions ∩ visibility, decided before any search (INV-06, INV-13)
        t = _Timer.start()
        await self._indexer.ensure_indexed(config.strategy)
        corpus = await corpus_scope(self._store, request.as_of)
        resolved = await resolve_scope(
            self._store, corpus, config.strategy, request.tenant_id, request.instrument_ids
        )
        scope = resolved.search
        stages.append(
            StageTrace(
                stage="scope",
                latency_ms=t.ms(),
                count=len(scope.version_ids),
                detail={
                    "versions_in_force": len(scope.version_ids),
                    "provisions_excluded": len(scope.excluded_provision_ids),
                    "versions_needing_review": resolved.needs_review,
                    "versions_excluded": resolved.excluded_versions,
                },
            )
        )

        # 2. direct provision-reference lookup
        forced: list[RetrievalUnit] = []
        reference_list: list[str] = []
        matched_target: dict[str, str] = {}
        if config.reference_lookup:
            t = _Timer.start()
            instruments = [
                i
                for i in await self._store.list_instruments()
                if i.id in {corpus.instrument_of.get(v) for v in scope.version_ids}
            ]
            parsed = parse_reference(request.query, instruments)
            identified = False
            if parsed is not None:
                ref_scope = scope
                if parsed.instrument_ids:
                    identified = True
                    ref_scope = replace(
                        scope,
                        version_ids=frozenset(
                            v
                            for v in scope.version_ids
                            if corpus.instrument_of.get(v) in parsed.instrument_ids
                        ),
                    )
                found = await self._index.by_reference(parsed.targets, ref_scope)
                for u in found:
                    matched_target[u.id] = next(
                        tgt for tgt in parsed.targets if within_reference(u.ref_path, tgt)
                    )
                if identified:
                    forced = list(found)
                else:
                    reference_list = [u.id for u in found]
            stages.append(
                StageTrace(
                    stage="reference_lookup",
                    latency_ms=t.ms(),
                    unit_ids=tuple(u for u in matched_target),
                    count=len(matched_target),
                    detail={
                        "references": len(parsed.targets) if parsed else 0,
                        "instrument_identified": identified,
                    },
                )
            )

        # 3. query expansion
        query = request.query
        if config.expansion is ExpansionKind.GLOSSARY:
            t = _Timer.start()
            query, added = self._glossary.expand(request.query)
            stages.append(
                StageTrace(
                    stage="expansion",
                    latency_ms=t.ms(),
                    count=len(added),
                    detail={"glossary": self._glossary.version},
                )
            )

        # 4. lexical + dense top-k, both scoped inside the query
        lists: list[list[str]] = []
        if config.retriever in (RetrieverKind.LEXICAL, RetrieverKind.HYBRID):
            t = _Timer.start()
            lexical = await self._index.lexical(query, scope, config.candidates)
            lists.append([s.unit_id for s in lexical])
            stages.append(
                StageTrace(
                    stage="lexical",
                    latency_ms=t.ms(),
                    unit_ids=tuple(lists[-1]),
                    count=len(lexical),
                )
            )
        embeddings = self._embeddings
        if embeddings is not None and config.retriever is not RetrieverKind.LEXICAL:
            t = _Timer.start()
            vector = await embeddings.embed_query(query)
            dense = await self._index.dense(vector, embeddings.model_id, scope, config.candidates)
            lists.append([s.unit_id for s in dense])
            stages.append(
                StageTrace(
                    stage="dense",
                    latency_ms=t.ms(),
                    unit_ids=tuple(lists[-1]),
                    count=len(dense),
                    detail={"model": embeddings.model_id},
                )
            )

        # 5. fusion (an unidentified reference match is one more list: boosted, not forced)
        t = _Timer.start()
        if reference_list:
            lists.append(reference_list)
        fused = [uid for uid, _ in rrf(lists, config.rrf_k)]
        stages.append(
            StageTrace(
                stage="fusion",
                latency_ms=t.ms(),
                unit_ids=tuple(fused[: config.candidates]),
                count=len(fused),
                detail={"rrf_k": config.rrf_k, "lists": len(lists)},
            )
        )

        # 6. optional rerank of the top-N fused units
        reranker = self._reranker
        if config.rerank and reranker is not None:  # a missing reranker fails in _check
            t = _Timer.start()
            head = fused[: config.rerank_top_n]
            units = {u.id: u for u in await self._index.units(head, request.tenant_id)}
            head = [uid for uid in head if uid in units]
            scores = await reranker.score(request.query, [units[uid].index_text for uid in head])
            order = sorted(range(len(head)), key=lambda i: (-scores[i], i))
            fused = [head[i] for i in order] + fused[config.rerank_top_n :]
            stages.append(
                StageTrace(
                    stage="rerank",
                    latency_ms=t.ms(),
                    unit_ids=tuple(head[i] for i in order),
                    count=len(head),
                    detail={"model": reranker.model_id},
                )
            )

        # Final order: identified reference matches first, then the ranked list.
        ordered: list[str] = []
        for uid in [u.id for u in forced] + fused:
            if uid not in ordered:
                ordered.append(uid)
        top_ids = ordered[: config.top_k]
        by_id = {u.id: u for u in forced}
        by_id |= {
            u.id: u
            for u in await self._index.units(
                [i for i in top_ids if i not in by_id], request.tenant_id
            )
        }
        top = [by_id[uid] for uid in top_ids if uid in by_id]

        # 7-8. evidence, breadcrumbs and context expansion
        t = _Timer.start()
        builder = ContextBuilder(self._store, corpus, trace_id)
        hits: list[RetrievedEvidence] = []
        for rank, u in enumerate(top, start=1):
            heading, trail = await builder.location(u)
            hits.append(
                RetrievedEvidence(
                    evidence=await builder.hit_evidence(u),
                    role="hit",
                    rank=rank,
                    unit_id=u.id,
                    heading=heading,
                    breadcrumb=trail,
                    matched_reference=matched_target.get(u.id),
                )
            )
        context: Sequence[RetrievedEvidence] = ()
        if config.context and config.max_context_items:
            context = await builder.expand(list(enumerate(top, start=1)), config.max_context_items)
        stages.append(
            StageTrace(
                stage="context",
                latency_ms=t.ms(),
                count=len(context),
                detail={
                    "definitions": sum(1 for c in context if c.role == "definition"),
                    "cross_references": sum(1 for c in context if c.role == "cross_reference"),
                },
            )
        )

        trace = RetrievalTrace(
            trace_id=trace_id,
            query_sha256=hashlib.sha256(request.query.encode()).hexdigest(),
            query_chars=len(request.query),
            as_of=request.as_of,
            tenant_id=request.tenant_id,
            config=config,
            embedding_model=self._embeddings.model_id if self._embeddings else None,
            reranker_model=self._reranker.model_id if self._reranker and config.rerank else None,
            stages=tuple(stages),
            total_latency_ms=total.ms(),
        )
        if self._traces is not None:
            await self._traces.save(trace)  # INV-12: every search is traceable afterwards
        return RetrievalResult(hits=tuple(hits), context=tuple(context), trace=trace)
