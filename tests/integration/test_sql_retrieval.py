"""Retrieval on Postgres (Alembic 0004): M3-AT3 with real tenant rows, and the M3-AT1/AT2/AT4
behaviours through the SQL index (FTS + pgvector), traces persisted and tenant-scoped,
append-only units."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date
from pathlib import Path

import psycopg
import pytest

from financial_docs_copilot.adapters.persistence.corpus_store import SqlCorpusStore
from financial_docs_copilot.adapters.persistence.retrieval_index import (
    SqlRetrievalIndex,
    SqlRetrievalTraceStore,
)
from financial_docs_copilot.adapters.retrieval.hash_embeddings import HashEmbeddings
from financial_docs_copilot.adapters.retrieval.overlap_reranker import OverlapReranker
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.domain.corpus import current_versions
from financial_docs_copilot.domain.retrieval import (
    RetrievalConfig,
    RetrievalRequest,
    RetrievalUnit,
    RetrieverKind,
    UnitStrategy,
    Visibility,
)
from financial_docs_copilot.ports.retrieval import SearchScope
from financial_docs_copilot.services.corpus_reader import KnowledgeCorpusReader
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService
from unit.services.ingestion._synthetic import sync_synthetic

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

D = date.fromisoformat


@pytest.fixture
async def sql(
    database_url: str, tmp_path: Path
) -> AsyncIterator[tuple[SqlCorpusStore, SqlRetrievalIndex]]:
    store = SqlCorpusStore.from_url(database_url)
    index = SqlRetrievalIndex.from_url(database_url)
    await sync_synthetic(store, tmp_path / "blobs")
    yield store, index
    await index.aclose()
    await store.aclose()


def _service(store: SqlCorpusStore, index: SqlRetrievalIndex) -> RetrievalService:
    return RetrievalService(
        store,
        index,
        SequentialIdGenerator(f"it-{uuid.uuid4().hex[:6]}"),
        embeddings=HashEmbeddings(),
        reranker=OverlapReranker(),
        traces=SqlRetrievalTraceStore(index.engine),
    )


def _policy_unit(tenant: str, text: str, version: str) -> RetrievalUnit:
    uid = f"pol-{tenant}-{uuid.uuid4().hex[:8]}"
    return RetrievalUnit(
        id=uid,
        strategy=UnitStrategy.PROVISION,
        visibility=Visibility.TENANT,
        tenant_id=tenant,
        instrument_id=f"policy-{tenant}",
        version_id=version,
        provision_id=f"{uid}-p",
        provision_ids=(f"{uid}-p",),
        path="s.1",
        ref_path="s.1",
        char_start=0,
        char_end=len(text),
        text=text,
        content_hash="x" * 64,
    )


async def test_at3_tenant_a_never_sees_tenant_b_units(
    sql: tuple[SqlCorpusStore, SqlRetrievalIndex],
) -> None:
    _, index = sql
    secret = f"zebracorn{uuid.uuid4().hex[:6]}"  # a word only the policy units contain
    a = _policy_unit("tenant-a", f"Tenant A retains {secret} records for seven years.", "pa-v1")
    b = _policy_unit("tenant-b", f"Tenant B retains {secret} records for nine years.", "pb-v1")
    emb = HashEmbeddings()
    await index.add([a, b], await emb.embed_documents([a.text, b.text]), emb.model_id)
    # Even with both tenants' policy versions listed, only the caller's units come back.
    both = frozenset({"pa-v1", "pb-v1"})
    for tenant, own, other in (("tenant-a", a, b), ("tenant-b", b, a)):
        scope = SearchScope(UnitStrategy.PROVISION, tenant, frozenset(), tenant_version_ids=both)
        lexical = {s.unit_id for s in await index.lexical(secret, scope, 50)}
        dense = {
            s.unit_id
            for s in await index.dense(await emb.embed_query(secret), emb.model_id, scope, 50)
        }
        refs = {u.id for u in await index.by_reference(["s.1"], scope)}
        assert own.id in lexical and own.id in dense and own.id in refs
        assert other.id not in lexical | dense | refs
        assert {u.id for u in await index.units([a.id, b.id], tenant)} == {own.id}


async def test_tenant_unit_without_tenant_id_is_rejected_by_the_database(
    database_url: str,
) -> None:
    with (
        psycopg.connect(database_url.replace("+psycopg", "")) as conn,
        pytest.raises(psycopg.errors.CheckViolation),
    ):
        conn.execute(
            "INSERT INTO retrieval_units (id, strategy, visibility, tenant_id, instrument_id, "
            "version_id, provision_id, provision_ids, path, ref_path, char_start, char_end, "
            "part, text, content_hash, created_at) VALUES ('bad', 'provision', 'tenant', NULL, "
            "'i', 'v', 'p', ARRAY['p'], 's.1', 's.1', 0, 1, 0, 'x', 'h', now())"
        )


async def test_sql_pipeline_follows_as_of_and_references(
    sql: tuple[SqlCorpusStore, SqlRetrievalIndex],
) -> None:
    store, index = sql
    service = _service(store, index)
    rows = {r.manifest_key: r.id for r in current_versions(await store.list_versions())}

    async def search(q: str, as_of: str, **cfg: object):  # type: ignore[no-untyped-def]
        return await service.search(
            RetrievalRequest(
                query=q,
                as_of=D(as_of),
                tenant_id="tenant-a",
                config=RetrievalConfig.model_validate(cfg),
            )
        )

    q = "How long must a bank keep transaction records?"
    before = await search(q, "2025-12-31")
    after = await search(q, "2026-01-01")

    def paths(r):  # type: ignore[no-untyped-def]
        return {
            (h.evidence.provenance.version_id, h.evidence.provenance.provision_path) for h in r.hits
        }

    assert (rows["syn-kyc@2025"], "s.6 > 6.2") in paths(before)
    assert (rows["syn-kyc@2025"], "s.6 > 6.2") not in paths(after)
    assert (rows["syn-notice-01@2025"], "s.1 > 1.2") in paths(after)

    ref = await search("section 3(2)(c) of the Act", "2026-01-01")
    assert ref.hits[0].evidence.provenance.provision_path == "Part II > s.3 > (2)(c)"

    # Stemming: Postgres FTS matches "kept" to "keep"/"keeps"; the lexical list isn't empty.
    lexical_only = await search("records kept", "2026-01-01", retriever=RetrieverKind.LEXICAL)
    assert lexical_only.hits

    # AT2 on Postgres, all three unit strategies: everything returned is served by the reader.
    reader = KnowledgeCorpusReader(store)
    for strategy in UnitStrategy:
        for as_of in ("2025-06-30", "2025-07-01", "2026-01-01"):
            result = await search(q, as_of, strategy=strategy, rerank=True)
            for item in (*result.hits, *result.context):
                p = item.evidence.provenance
                served = await reader.provision(p.provision_id, D(as_of))
                assert served is not None and served.version_id == p.version_id

    # The trace is persisted, and only its own tenant can read it.
    traces = SqlRetrievalTraceStore(index.engine)
    saved = await traces.get(after.trace.trace_id, "tenant-a")
    assert saved is not None and saved.query_sha256 == after.trace.query_sha256
    assert await traces.get(after.trace.trace_id, "tenant-b") is None


async def test_reindexing_is_a_no_op_and_units_are_append_only(
    sql: tuple[SqlCorpusStore, SqlRetrievalIndex], database_url: str
) -> None:
    store, index = sql
    service = _service(store, index)
    await service.indexer.ensure_indexed(UnitStrategy.PROVISION)
    assert await service.indexer.ensure_indexed(UnitStrategy.PROVISION) == 0
    with (
        psycopg.connect(database_url.replace("+psycopg", "")) as conn,
        pytest.raises(psycopg.errors.RaiseException, match="append-only"),
    ):
        conn.execute("UPDATE retrieval_units SET text = 'changed'")


async def test_empty_scope_returns_nothing(sql: tuple[SqlCorpusStore, SqlRetrievalIndex]) -> None:
    _, index = sql
    scope = SearchScope(UnitStrategy.PROVISION, "tenant-a", frozenset())
    assert await index.lexical("records", scope, 10) == []
    assert await index.dense([0.1] * 384, HashEmbeddings().model_id, scope, 10) == []
    assert replace(scope, version_ids=frozenset({"x"})).version_ids == {"x"}
