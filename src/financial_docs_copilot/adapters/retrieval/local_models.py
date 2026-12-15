"""Local embedding and reranking models via sentence-transformers (INV-16: no API key, no
hosted service). Optional: install with `uv sync --group embeddings`.

Models are downloaded once from Hugging Face on first use and cached locally; after that they
run offline. Inference runs in a worker thread so the event loop stays free.

`model_id` records the model name and the library version, for traces and eval reports.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

# bge v1.5 models are trained with this instruction on queries (not on passages).
_QUERY_INSTRUCTIONS = {
    "BAAI/bge-small-en-v1.5": "Represent this sentence for searching relevant passages: ",
    "BAAI/bge-base-en-v1.5": "Represent this sentence for searching relevant passages: ",
}


def _require() -> Any:
    try:
        import sentence_transformers
    except ImportError as exc:  # pragma: no cover - depends on the optional group
        msg = (
            "local models need the optional 'embeddings' group: uv sync --group embeddings "
            "(or set EMBEDDING_PROVIDER=mock / RERANKER_PROVIDER=none)"
        )
        raise RuntimeError(msg) from exc
    return sentence_transformers


class SentenceTransformerEmbeddings:
    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL, batch_size: int = 32) -> None:
        st = _require()
        self._name = model_name
        self._model = st.SentenceTransformer(model_name, device="cpu")
        get_dim = (
            getattr(self._model, "get_embedding_dimension", None)
            or self._model.get_sentence_embedding_dimension
        )
        self._dim = int(get_dim())
        self._batch_size = batch_size
        self._query_prefix = _QUERY_INSTRUCTIONS.get(model_name, "")
        self._version = st.__version__

    @property
    def model_id(self) -> str:
        return f"{self._name} (sentence-transformers {self._version})"

    @property
    def dim(self) -> int:
        return self._dim

    def _encode(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [[float(x) for x in row] for row in vectors]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._encode, texts)

    async def embed_query(self, text: str) -> list[float]:
        (vector,) = await asyncio.to_thread(self._encode, [self._query_prefix + text])
        return vector


class CrossEncoderReranker:
    """Scores (query, passage) pairs. The scores order results; they are not probabilities
    of relevance and are never shown as confidence (INV-09)."""

    def __init__(self, model_name: str = DEFAULT_RERANKER_MODEL) -> None:
        st = _require()
        self._name = model_name
        self._model = st.CrossEncoder(model_name, device="cpu")
        self._version = st.__version__

    @property
    def model_id(self) -> str:
        return f"{self._name} (sentence-transformers {self._version})"

    def _predict(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        scores = self._model.predict([(query, t) for t in texts], show_progress_bar=False)
        return [float(s) for s in scores]

    async def score(self, query: str, texts: Sequence[str]) -> list[float]:
        return await asyncio.to_thread(self._predict, query, texts)
