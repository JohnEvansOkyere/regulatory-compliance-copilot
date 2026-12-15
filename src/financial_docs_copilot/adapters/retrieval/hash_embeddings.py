"""Deterministic hash embeddings for tests and CI (INV-16): no model, no download.

Feature hashing of word unigrams and bigrams into a signed, L2-normalised vector. Similar wording
gives similar vectors; it has no notion of meaning, so it measures the pipeline, not semantic
retrieval. Reports that use it say so (model_id "hash-embeddings-v1").
"""

from __future__ import annotations

import hashlib
import itertools
import math
from collections.abc import Sequence

from financial_docs_copilot.services.retrieval.tokens import terms


class HashEmbeddings:
    def __init__(self, dim: int = 384) -> None:  # 384 = the Postgres vector column
        if dim < 8:
            msg = "dim must be >= 8"
            raise ValueError(msg)
        self._dim = dim

    @property
    def model_id(self) -> str:
        return f"hash-embeddings-v1-d{self._dim}"

    @property
    def dim(self) -> int:
        return self._dim

    def _vector(self, text: str) -> list[float]:
        words = terms(text)
        features = words + [f"{a} {b}" for a, b in itertools.pairwise(words)]
        vec = [0.0] * self._dim
        for f in features:
            digest = hashlib.blake2b(f.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self._dim
            vec[index] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec] if norm else vec

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._vector(text)
