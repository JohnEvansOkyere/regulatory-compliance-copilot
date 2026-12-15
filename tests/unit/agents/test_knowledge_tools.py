"""The corpus agent tools read the ingested corpus through the same registry, allow-lists and
result schemas as in M1 (M2: "tools return real data"). As-of filtering is enforced by the
reader, never by the model (INV-06)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.agents.config import AgentsConfig
from financial_docs_copilot.agents.tools.context import ToolContext, ToolDeps
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tools.schemas import (
    FollowCrossReferenceResult,
    GetDefinitionResult,
    GetProvisionResult,
    SearchProvisionsResult,
)
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.domain.corpus import current_versions
from financial_docs_copilot.services.corpus_reader import KnowledgeCorpusReader
from unit.agents.support import RUN_ID, SpyFixtureSource
from unit.services.ingestion._synthetic import sync_synthetic

pytestmark = pytest.mark.anyio

AGENT = "research"


async def _no_backoff(attempt: int) -> None:
    return None


@pytest.fixture
async def corpus(tmp_path: Path) -> InMemoryCorpusStore:
    store = InMemoryCorpusStore()
    await sync_synthetic(store, tmp_path / "blobs")
    return store


@pytest.fixture
def knowledge_registry(
    agents_config: AgentsConfig,
    tracer: Tracer,
    fixtures: SpyFixtureSource,
    corpus: InMemoryCorpusStore,
) -> ToolRegistry:
    return ToolRegistry(
        tool_catalog().values(),
        agents_config,
        tracer=tracer,
        deps=ToolDeps(fixtures=fixtures, corpus=KnowledgeCorpusReader(corpus)),
        backoff=_no_backoff,
    )


def _ctx(as_of: str) -> ToolContext:
    principal = Principal(tenant_id="tenant-a", user_id="u1", role=Role.ANALYST)
    return ToolContext(
        tenant_id="tenant-a", principal=principal, as_of=date.fromisoformat(as_of), run_id=RUN_ID
    )


async def _pid(store: InMemoryCorpusStore, key: str, path: str) -> str:
    (row,) = [r for r in current_versions(await store.list_versions()) if r.manifest_key == key]
    return next(p.id for p in await store.provisions(row.id) if p.path == path)


async def test_get_provision_returns_the_text_in_force_on_the_as_of_date(
    knowledge_registry: ToolRegistry, corpus: InMemoryCorpusStore, fixtures: SpyFixtureSource
) -> None:
    target = await _pid(corpus, "syn-kyc@2025", "s.6 > 6.2")
    before = await knowledge_registry.invoke(
        AGENT, "get_provision", {"provision_id": target}, _ctx("2025-12-31")
    )
    after = await knowledge_registry.invoke(
        AGENT, "get_provision", {"provision_id": target}, _ctx("2026-01-01")
    )
    assert isinstance(before.result, GetProvisionResult) and before.result.provision
    assert isinstance(after.result, GetProvisionResult) and after.result.provision
    assert "five years" in before.result.provision.text
    assert "ten years" in after.result.provision.text
    assert after.result.provision.instrument_id == "syn-notice-01"
    assert fixtures.reads == []  # nothing read from the M1 fixtures


async def test_search_definitions_and_references_use_the_ingested_corpus(
    knowledge_registry: ToolRegistry, corpus: InMemoryCorpusStore
) -> None:
    ctx = _ctx("2026-02-01")
    search = await knowledge_registry.invoke(
        AGENT, "search_provisions", {"query": "suspicious transaction report", "top_k": 3}, ctx
    )
    assert isinstance(search.result, SearchProvisionsResult) and search.result.hits
    assert all(len(h.snippet) <= 280 for h in search.result.hits)

    definition = await knowledge_registry.invoke(
        AGENT, "get_definition", {"term": "beneficial owner", "instrument_id": "syn-kyc"}, ctx
    )
    assert isinstance(definition.result, GetDefinitionResult)
    assert [d.term for d in definition.result.definitions] == ["beneficial owner"]

    s8 = await _pid(corpus, "syn-act@2024", "Part III > s.8")
    refs = await knowledge_registry.invoke(
        AGENT, "follow_cross_reference", {"provision_id": s8}, ctx
    )
    assert isinstance(refs.result, FollowCrossReferenceResult)
    assert any(t.resolved for t in refs.result.targets)
    assert any(not t.resolved for t in refs.result.targets)  # external Act: unresolved


async def test_a_provision_not_in_force_is_absent_not_invented(
    knowledge_registry: ToolRegistry, corpus: InMemoryCorpusStore
) -> None:
    draft = await _pid(corpus, "syn-guideline-onboarding@2026-draft", "para.2")
    found = await knowledge_registry.invoke(
        AGENT, "get_provision", {"provision_id": draft}, _ctx("2030-01-01")
    )
    assert isinstance(found.result, GetProvisionResult) and found.result.provision is None


async def test_search_provisions_uses_hybrid_retrieval_scoped_by_the_run(
    agents_config: AgentsConfig,
    tracer: Tracer,
    fixtures: SpyFixtureSource,
    corpus: InMemoryCorpusStore,
) -> None:
    # M3: the tool runs the retrieval pipeline. The as-of date and tenant come from the run
    # context (INV-13); the amended KYC 6.2 is served as the Notice's text after 2026-01-01.
    from financial_docs_copilot.adapters.retrieval.hash_embeddings import HashEmbeddings
    from financial_docs_copilot.adapters.retrieval.memory_index import (
        InMemoryRetrievalIndex,
        InMemoryRetrievalTraceStore,
    )
    from financial_docs_copilot.core.ids import SequentialIdGenerator
    from financial_docs_copilot.services.retrieval.pipeline import RetrievalService

    traces = InMemoryRetrievalTraceStore()
    retrieval = RetrievalService(
        corpus,
        InMemoryRetrievalIndex(),
        SequentialIdGenerator("r"),
        embeddings=HashEmbeddings(),
        traces=traces,
    )
    registry = ToolRegistry(
        tool_catalog().values(),
        agents_config,
        tracer=tracer,
        deps=ToolDeps(fixtures=fixtures, corpus=KnowledgeCorpusReader(corpus), retrieval=retrieval),
        backoff=_no_backoff,
    )
    q = {"query": "how long must a bank keep transaction records", "top_k": 5}
    before = await registry.invoke(AGENT, "search_provisions", q, _ctx("2025-12-31"))
    after = await registry.invoke(AGENT, "search_provisions", q, _ctx("2026-01-01"))
    assert isinstance(before.result, SearchProvisionsResult)
    assert isinstance(after.result, SearchProvisionsResult)
    assert any(h.path == "s.6 > 6.2" for h in before.result.hits)
    assert not any(
        h.instrument_id == "syn-kyc" and h.path == "s.6 > 6.2" for h in after.result.hits
    )
    assert any(h.instrument_id == "syn-notice-01" for h in after.result.hits)
    trace_id = after.result.retrieval_trace_id
    assert trace_id is not None
    saved = await traces.get(trace_id, "tenant-a")
    assert saved is not None and saved.as_of == date(2026, 1, 1)
    assert await traces.get(trace_id, "tenant-b") is None
