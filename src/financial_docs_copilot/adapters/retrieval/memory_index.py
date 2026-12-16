"""In-memory `RetrievalIndex`: Okapi BM25 and exact cosine search (INV-16).

Scope is applied before scoring: only in-scope units are ever scored, so nothing outside the
scope can enter a top-k (INV-13). BM25 collection statistics (document frequency, average
length) are per unit strategy, over every stored unit of that strategy, as a database index
would keep them; they never depend on the caller's scope.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from financial_docs_copilot.domain.retrieval import (
    RetrievalTrace,
    RetrievalUnit,
    UnitStrategy,
    Visibility,
    within_reference,
)
from financial_docs_copilot.ports.retrieval import ScoredUnit, SearchScope
from financial_docs_copilot.services.retrieval.tokens import terms

K1 = 1.2
B = 0.75


@dataclass
class _Collection:
    units: dict[str, RetrievalUnit] = field(default_factory=dict)
    tf: dict[str, Counter[str]] = field(default_factory=dict)
    length: dict[str, int] = field(default_factory=dict)
    df: Counter[str] = field(default_factory=Counter)
    vectors: dict[str, dict[str, tuple[float, ...]]] = field(default_factory=dict)  # model → id

    @property
    def avg_length(self) -> float:
        return sum(self.length.values()) / len(self.length) if self.length else 0.0


def in_scope(unit: RetrievalUnit, scope: SearchScope) -> bool:
    if unit.strategy is not scope.strategy:
        return False
    if any(p in scope.excluded_provision_ids for p in unit.provision_ids):
        return False
    if unit.visibility is Visibility.PUBLIC:
        return unit.tenant_id is None and unit.version_id in scope.version_ids
    return unit.tenant_id == scope.tenant_id and unit.version_id in scope.tenant_version_ids


class InMemoryRetrievalIndex:
    def __init__(self) -> None:
        self._collections: dict[UnitStrategy, _Collection] = {}

    def _col(self, strategy: UnitStrategy) -> _Collection:
        return self._collections.setdefault(strategy, _Collection())

    async def indexed_versions(
        self, strategy: UnitStrategy, embedding_model: str | None
    ) -> frozenset[str]:
        col = self._col(strategy)
        if embedding_model is None:
            return frozenset(u.version_id for u in col.units.values())
        vectors = col.vectors.get(embedding_model, {})
        return frozenset(u.version_id for uid, u in col.units.items() if uid in vectors)

    async def add(
        self,
        units: Sequence[RetrievalUnit],
        vectors: Sequence[Sequence[float]] | None,
        embedding_model: str | None,
    ) -> None:
        if vectors is not None and (embedding_model is None or len(vectors) != len(units)):
            msg = "vectors need an embedding model and one vector per unit"
            raise ValueError(msg)
        for i, unit in enumerate(units):
            col = self._col(unit.strategy)
            if unit.id not in col.units:
                tf = Counter(terms(unit.index_text))
                col.units[unit.id] = unit
                col.tf[unit.id] = tf
                col.length[unit.id] = sum(tf.values())
                col.df.update(tf.keys())
            if vectors is not None and embedding_model is not None:
                col.vectors.setdefault(embedding_model, {})[unit.id] = tuple(vectors[i])

    async def lexical(self, query: str, scope: SearchScope, k: int) -> Sequence[ScoredUnit]:
        col = self._col(scope.strategy)
        wanted = Counter(terms(query))
        if not wanted or not col.units:
            return []
        n = len(col.units)
        avg = col.avg_length or 1.0
        idf = {t: math.log(1 + (n - col.df[t] + 0.5) / (col.df[t] + 0.5)) for t in wanted}
        scored: list[ScoredUnit] = []
        for uid, unit in col.units.items():
            if not in_scope(unit, scope):
                continue
            tf, length = col.tf[uid], col.length[uid]
            score = 0.0
            for t, q in wanted.items():
                f = tf.get(t, 0)
                if f:
                    score += q * idf[t] * f * (K1 + 1) / (f + K1 * (1 - B + B * length / avg))
            if score > 0:
                scored.append(ScoredUnit(uid, score))
        scored.sort(key=lambda s: (-s.score, s.unit_id))
        return scored[:k]

    async def dense(
        self, vector: Sequence[float], embedding_model: str, scope: SearchScope, k: int
    ) -> Sequence[ScoredUnit]:
        col = self._col(scope.strategy)
        vectors = col.vectors.get(embedding_model, {})
        q_norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        scored: list[ScoredUnit] = []
        for uid, v in vectors.items():
            if not in_scope(col.units[uid], scope):
                continue
            v_norm = math.sqrt(sum(x * x for x in v)) or 1.0
            cos = sum(a * b for a, b in zip(vector, v, strict=True)) / (q_norm * v_norm)
            scored.append(ScoredUnit(uid, cos))
        scored.sort(key=lambda s: (-s.score, s.unit_id))
        return scored[:k]

    async def units(self, unit_ids: Sequence[str], tenant_id: str) -> Sequence[RetrievalUnit]:
        out: list[RetrievalUnit] = []
        for uid in unit_ids:
            for col in self._collections.values():
                unit = col.units.get(uid)
                if unit is not None and unit.tenant_id in (None, tenant_id):
                    out.append(col.units[uid])
                    break
        return out

    async def by_reference(
        self, targets: Sequence[str], scope: SearchScope
    ) -> Sequence[RetrievalUnit]:
        col = self._col(scope.strategy)
        found = [
            u
            for u in col.units.values()
            if in_scope(u, scope) and any(within_reference(u.ref_path, t) for t in targets)
        ]
        return sorted(found, key=lambda u: (u.version_id, u.char_start, u.part))


class InMemoryRetrievalTraceStore:
    def __init__(self, limit: int = 10_000) -> None:
        self._traces: dict[str, RetrievalTrace] = {}
        self._limit = limit

    async def save(self, trace: RetrievalTrace) -> None:
        if len(self._traces) >= self._limit:  # bounded: drop the oldest
            self._traces.pop(next(iter(self._traces)))
        self._traces[trace.trace_id] = trace

    async def get(self, trace_id: str, tenant_id: str) -> RetrievalTrace | None:
        trace = self._traces.get(trace_id)
        return trace if trace is not None and trace.tenant_id == tenant_id else None
