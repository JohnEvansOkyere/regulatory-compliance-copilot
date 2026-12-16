"""M3-AT1, AT2, AT4 on the synthetic corpus, plus trace hygiene (INV-15) and config errors.

AT2's check is independent of the retrieval code: every returned item must be served as
itself by the agent tools' reader (`KnowledgeCorpusReader.provision`) on the same date.
"""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import date

import pytest

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.retrieval.memory_index import InMemoryRetrievalIndex
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.domain.corpus import current_versions
from financial_docs_copilot.domain.retrieval import (
    ExpansionKind,
    RetrievalConfig,
    RetrievalRequest,
    RetrievalResult,
    RetrieverKind,
    UnitStrategy,
)
from financial_docs_copilot.services.corpus_reader import KnowledgeCorpusReader, corpus_scope
from financial_docs_copilot.services.retrieval.pipeline import (
    RetrievalConfigError,
    RetrievalService,
)
from financial_docs_copilot.services.retrieval.scope import resolve_scope

pytestmark = pytest.mark.anyio

D = date.fromisoformat


async def _row(store: InMemoryCorpusStore, key: str) -> str:
    (row,) = [r for r in current_versions(await store.list_versions()) if r.manifest_key == key]
    return row.id


async def _search(
    service: RetrievalService, query: str, as_of: str, **config: object
) -> RetrievalResult:
    return await service.search(
        RetrievalRequest(
            query=query,
            as_of=D(as_of),
            tenant_id="tenant-a",
            instrument_ids=tuple(config.pop("instrument_ids", ())),  # type: ignore[arg-type]
            config=RetrievalConfig.model_validate(config),
        )
    )


def _paths(result: RetrievalResult) -> set[tuple[str, str]]:
    return {
        (h.evidence.provenance.version_id, h.evidence.provenance.provision_path)
        for h in result.hits
    }


# ── M3-AT1: as-of before and after an amendment; drafts never returned ──


async def test_at1_amended_provision_follows_the_as_of_date(
    store: InMemoryCorpusStore, service: RetrievalService
) -> None:
    kyc, notice = await _row(store, "syn-kyc@2025"), await _row(store, "syn-notice-01@2025")
    q = "How long must a bank keep transaction records?"
    before = _paths(await _search(service, q, "2025-12-31"))
    assert (kyc, "s.6 > 6.2") in before  # "five years"
    assert all(v != notice for v, _ in before)
    after = await _search(service, q, "2026-01-01")
    assert (notice, "s.1 > 1.2") in _paths(after)  # "ten years", from the amending Notice
    assert (kyc, "s.6 > 6.2") not in _paths(after)
    assert any("ten years" in h.evidence.text for h in after.hits)


async def test_at1_superseded_version_switches_on_its_end_date(
    store: InMemoryCorpusStore, service: RetrievalService
) -> None:
    v1, v2 = await _row(store, "syn-kyc@2024"), await _row(store, "syn-kyc@2025")
    q = "When must a bank verify the identity of a customer?"
    on_last_day = _paths(await _search(service, q, "2025-06-30"))
    assert (v1, "s.4 > 4.1") in on_last_day and all(v != v2 for v, _ in on_last_day)
    on_new_day = _paths(await _search(service, q, "2025-07-01"))
    assert (v2, "s.4 > 4.1") in on_new_day and all(v != v1 for v, _ in on_new_day)


@pytest.mark.parametrize("as_of", ["2024-01-01", "2026-06-01", "2099-01-01"])
async def test_at1_drafts_are_never_returned(
    store: InMemoryCorpusStore, service: RetrievalService, as_of: str
) -> None:
    draft = await _row(store, "syn-guideline-onboarding@2026-draft")
    result = await _search(service, "remote verification session recording onboarding", as_of)
    assert all(h.evidence.provenance.version_id != draft for h in result.hits)
    assert all(c.evidence.provenance.version_id != draft for c in result.context)


async def test_at1_restricting_to_an_instrument_keeps_its_amending_text(
    store: InMemoryCorpusStore, service: RetrievalService
) -> None:
    notice = await _row(store, "syn-notice-01@2025")
    result = await _search(
        service, "keep transaction records", "2026-01-01", instrument_ids=["syn-kyc"]
    )
    assert (notice, "s.1 > 1.2") in _paths(result)


# ── M3-AT2: never superseded or not-yet-effective, across every configuration (hard gate) ──

CONFIGS = [
    {"strategy": s, "retriever": r, "rerank": rr, "expansion": e}
    for s, r, rr, e in itertools.product(
        list(UnitStrategy), list(RetrieverKind), [False, True], list(ExpansionKind)
    )
]
DATES = ["2024-08-01", "2025-06-30", "2025-07-01", "2026-01-01"]
QUERIES = [
    "How long must a bank keep transaction records?",
    "verify customer identity KYC before establishing a relationship",
    "suspicious transaction report deadline",
]


async def test_at2_nothing_out_of_force_in_any_configuration(
    store: InMemoryCorpusStore, service: RetrievalService
) -> None:
    reader = KnowledgeCorpusReader(store)
    index = service._index  # the index the service searched
    checked = 0
    for config, as_of, query in itertools.product(CONFIGS, DATES, QUERIES):
        result = await _search(service, query, as_of, top_k=10, **config)
        for item in (*result.hits, *result.context):
            p = item.evidence.provenance
            served = await reader.provision(p.provision_id, D(as_of))
            assert served is not None, (config, as_of, p.provision_path)
            assert served.version_id == p.version_id and served.provision_id == p.provision_id
            if config["strategy"] is not UnitStrategy.FIXED:  # windows span provisions
                assert item.evidence.text in served.text
            checked += 1
        for hit in result.hits:  # a FIXED window must not overlap anything out of force
            (unit,) = await index.units([hit.unit_id or ""], "tenant-a")
            for pid in unit.provision_ids:
                assert await reader.provision(pid, D(as_of)) is not None, (config, as_of, pid)
    assert checked > 1000


async def test_at2_low_quality_ocr_pages_are_excluded_from_scope(
    store: InMemoryCorpusStore,
) -> None:
    kyc = await _row(store, "syn-kyc@2025")
    corpus = await corpus_scope(store, D("2025-08-01"))
    degraded = replace(corpus, low_pages={kyc: (1,)})
    resolved = await resolve_scope(store, degraded, UnitStrategy.PROVISION, "tenant-a")
    kyc_ids = {p.id for p in await store.provisions(kyc)}
    assert kyc_ids <= resolved.search.excluded_provision_ids


# ── M3-AT4: a direct reference returns that provision at rank 1 ──


@pytest.mark.parametrize("strategy", [UnitStrategy.PROVISION, UnitStrategy.PROVISION_HEADER])
@pytest.mark.parametrize("retriever", list(RetrieverKind))
async def test_at4_direct_reference_is_rank_1(
    service: RetrievalService, strategy: UnitStrategy, retriever: RetrieverKind
) -> None:
    result = await _search(
        service, "section 3(2)(c) of the Act", "2026-01-01", strategy=strategy, retriever=retriever
    )
    first = result.hits[0]
    assert first.evidence.provenance.instrument_id == "syn-act"
    assert first.evidence.provenance.provision_path == "Part II > s.3 > (2)(c)"
    assert first.matched_reference == "s.3 > (2)(c)"


@pytest.mark.parametrize(
    ("query", "instrument", "path"),
    [
        ("s. 3(2)(c) of Act 9001", "syn-act", "Part II > s.3 > (2)(c)"),
        ("paragraph 4.1 of the Know Your Customer Directive", "syn-kyc", "s.4 > 4.1"),
        ("What does para 6.2 of the Know Your Customer Directive require?", "syn-kyc", "s.6 > 6.2"),
    ],
)
async def test_at4_reference_forms(
    service: RetrievalService, query: str, instrument: str, path: str
) -> None:
    first = (await _search(service, query, "2025-08-01")).hits[0]
    assert (first.evidence.provenance.instrument_id, first.evidence.provenance.provision_path) == (
        instrument,
        path,
    )


async def test_at4_a_reference_to_an_amended_provision_is_not_served_as_current(
    service: RetrievalService,
) -> None:
    # On 2026-01-01 KYC 6.2 was replaced: its old words must not come back at rank 1.
    result = await _search(
        service, "paragraph 6.2 of the Know Your Customer Directive", "2026-01-01"
    )
    assert all(h.evidence.provenance.provision_path != "s.6 > 6.2" for h in result.hits)


async def test_at4_unidentified_instrument_is_boosted_not_forced(service: RetrievalService) -> None:
    result = await _search(service, "paragraph 4.1 of the Directive", "2025-08-01")
    lookup = next(s for s in result.trace.stages if s.stage == "reference_lookup")
    assert lookup.detail["instrument_identified"] is False
    assert any(h.matched_reference == "s.4 > 4.1" for h in result.hits)


# ── context, trace and configuration ──


async def test_context_adds_in_force_definitions(service: RetrievalService) -> None:
    result = await _search(
        service, "report a suspicious transaction within 24 hours", "2026-06-01", top_k=1
    )
    assert result.hits[0].evidence.provenance.provision_path == "Part II > s.14"
    defs = [c for c in result.context if c.role == "definition"]
    assert any("suspicious transaction" in c.evidence.text.lower() for c in defs)
    hit_provisions = {h.evidence.provenance.provision_id for h in result.hits}
    assert all(c.evidence.provenance.provision_id not in hit_provisions for c in result.context)
    assert all(c.via in hit_provisions for c in result.context)


async def test_trace_records_stages_but_never_the_query_text(service: RetrievalService) -> None:
    query = "Our internal policy XYZ-CONFIDENTIAL says records are kept 3 years"
    result = await _search(service, query, "2026-01-01", rerank=True)
    dumped = result.trace.model_dump_json()
    assert "XYZ-CONFIDENTIAL" not in dumped and "internal policy" not in dumped
    stages = [s.stage for s in result.trace.stages]
    assert stages == [
        "scope", "reference_lookup", "expansion", "lexical", "dense", "fusion", "rerank", "context",
    ]  # fmt: skip
    assert all(h.evidence.retrieval_trace_id == result.trace.trace_id for h in result.hits)
    assert [h.rank for h in result.hits] == list(range(1, len(result.hits) + 1))


async def test_evidence_carries_no_score(service: RetrievalService) -> None:
    result = await _search(service, "transaction records", "2026-01-01")
    dumped = result.hits[0].model_dump()
    assert not any("score" in key or "confidence" in key for key in dumped)


async def test_dense_or_rerank_without_a_model_is_a_config_error(
    store: InMemoryCorpusStore,
) -> None:
    bare = RetrievalService(store, InMemoryRetrievalIndex(), SequentialIdGenerator())
    with pytest.raises(RetrievalConfigError, match="embeddings"):
        await _search(bare, "records", "2026-01-01")  # default retriever is hybrid
    with pytest.raises(RetrievalConfigError, match="reranker"):
        await _search(bare, "records", "2026-01-01", retriever="lexical", rerank=True)
    ok = await _search(bare, "records", "2026-01-01", retriever="lexical")
    assert ok.hits and ok.trace.embedding_model is None
