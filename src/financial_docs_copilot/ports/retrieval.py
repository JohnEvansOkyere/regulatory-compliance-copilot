"""Retrieval ports: embeddings, the unit index (lexical + dense), and the reranker (INV-16).

Each has a deterministic offline implementation (hash embeddings, in-memory BM25/cosine index,
token-overlap reranker) and a local one (sentence-transformers, Postgres FTS + pgvector).

Scope is applied **inside** every search, before top-k (INV-13; M3 pitfall: post-filtering
leaks and hurts recall). An index must never return a unit outside `SearchScope`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from financial_docs_copilot.domain.retrieval import RetrievalTrace, RetrievalUnit, UnitStrategy


@dataclass(frozen=True)
class SearchScope:
    """Which units a search may consider.

    A unit is in scope when it has `strategy`, none of its `provision_ids` is excluded
    (superseded by an amendment, uncertain, or on a low-quality OCR page on the as-of date), and
    either it is **public** with its version in `version_ids` (in force on the as-of date), or
    it is **tenant-private, belongs to `tenant_id`**, and its version is in
    `tenant_version_ids` (the tenant's current policy versions, from M6). The tenant check is
    applied even when a version ID is listed, so a wrong version list can't leak (INV-13).
    """

    strategy: UnitStrategy
    tenant_id: str
    version_ids: frozenset[str]
    excluded_provision_ids: frozenset[str] = frozenset()
    tenant_version_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ScoredUnit:
    unit_id: str
    score: float  # a rank signal only, never a confidence (INV-09)


class Embeddings(Protocol):
    @property
    def model_id(self) -> str:
        """Name and version, recorded in traces and eval reports."""
        ...

    @property
    def dim(self) -> int: ...

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    @property
    def model_id(self) -> str: ...

    async def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """One relevance signal per text, same order (higher = more relevant)."""
        ...


class RetrievalIndex(Protocol):
    async def indexed_versions(
        self, strategy: UnitStrategy, embedding_model: str | None
    ) -> frozenset[str]:
        """Versions whose units for `strategy` are stored (with vectors from
        `embedding_model`, when given)."""
        ...

    async def add(
        self,
        units: Sequence[RetrievalUnit],
        vectors: Sequence[Sequence[float]] | None,
        embedding_model: str | None,
    ) -> None:
        """Store units (idempotent by unit ID) and, if given, their vectors."""
        ...

    async def lexical(self, query: str, scope: SearchScope, k: int) -> Sequence[ScoredUnit]:
        """Best `k` in-scope units by keyword relevance, best first."""
        ...

    async def dense(
        self, vector: Sequence[float], embedding_model: str, scope: SearchScope, k: int
    ) -> Sequence[ScoredUnit]:
        """Best `k` in-scope units by vector similarity, best first."""
        ...

    async def units(self, unit_ids: Sequence[str], tenant_id: str) -> Sequence[RetrievalUnit]:
        """Units by ID (any order). Only units the tenant may see come back: public units and
        the tenant's own, filtered in the query (INV-13); other and unknown IDs are skipped."""
        ...

    async def by_reference(
        self, targets: Sequence[str], scope: SearchScope
    ) -> Sequence[RetrievalUnit]:
        """In-scope units whose `ref_path` is a target or lies inside one (`ref_path` starts
        with the target followed by " > " or "("), in (version, char_start) order. Used by
        direct provision-reference lookup, which matches paths, not text."""
        ...


class RetrievalTraceStore(Protocol):
    """Append-only store of retrieval traces (INV-12). Reads are tenant-scoped (INV-13)."""

    async def save(self, trace: RetrievalTrace) -> None: ...

    async def get(self, trace_id: str, tenant_id: str) -> RetrievalTrace | None:
        """The trace, or None if unknown *or* owned by another tenant (never revealed)."""
        ...
