from __future__ import annotations

from pathlib import Path

import pytest

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.retrieval.hash_embeddings import HashEmbeddings
from financial_docs_copilot.adapters.retrieval.memory_index import InMemoryRetrievalIndex
from financial_docs_copilot.adapters.retrieval.overlap_reranker import OverlapReranker
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.services.retrieval.expansion import load_glossary
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService
from unit.services.ingestion._synthetic import sync_synthetic

ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def store(tmp_path: Path) -> InMemoryCorpusStore:
    s = InMemoryCorpusStore()
    await sync_synthetic(s, tmp_path / "blobs")
    return s


@pytest.fixture
def service(store: InMemoryCorpusStore) -> RetrievalService:
    return RetrievalService(
        store,
        InMemoryRetrievalIndex(),
        SequentialIdGenerator("t"),
        embeddings=HashEmbeddings(),
        reranker=OverlapReranker(),
        glossary=load_glossary(ROOT / "config" / "glossary.yaml"),
    )
