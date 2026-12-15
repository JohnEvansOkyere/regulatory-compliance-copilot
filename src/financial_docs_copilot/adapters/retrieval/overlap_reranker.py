"""Deterministic reranker for tests (INV-16): share of query terms present in the text.
Stands in for a cross-encoder so the rerank stage is exercised offline."""

from __future__ import annotations

from collections.abc import Sequence

from financial_docs_copilot.services.retrieval.tokens import terms


class OverlapReranker:
    @property
    def model_id(self) -> str:
        return "overlap-reranker-v1"

    async def score(self, query: str, texts: Sequence[str]) -> list[float]:
        wanted = set(terms(query))
        if not wanted:
            return [0.0 for _ in texts]
        return [len(wanted & set(terms(t))) / len(wanted) for t in texts]
