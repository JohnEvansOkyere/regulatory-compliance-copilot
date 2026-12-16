"""The suite on the synthetic corpus: AT2 gate (and that it does catch a violation), scoring,
the regression comparison (M3-AT7), the report, and the gh_public evaluation assumption."""

from __future__ import annotations

import copy
import re
import shutil
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from financial_docs_copilot.adapters.retrieval.hash_embeddings import HashEmbeddings
from financial_docs_copilot.adapters.retrieval.memory_index import InMemoryRetrievalIndex
from financial_docs_copilot.adapters.retrieval.overlap_reranker import OverlapReranker
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.domain.retrieval import (
    RetrievalRequest,
    RetrievalResult,
    RetrievalUnit,
    Visibility,
)
from financial_docs_copilot.evals.corpora import (
    ASSUMED_COMMENCEMENT,
    CorpusBuildError,
    EvalCorpus,
    assume_verified,
    build_corpus,
)
from financial_docs_copilot.evals.datasets import EvalExample, load_dataset
from financial_docs_copilot.evals.report import render_markdown, summary_json
from financial_docs_copilot.evals.retrieval_suite import (
    Variant,
    compare_to_baseline,
    grid,
    run_corpus,
    summarise,
)
from financial_docs_copilot.ports.retrieval import RetrievalIndex
from financial_docs_copilot.services.retrieval.expansion import load_glossary
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService

ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.anyio
PRIMARY = Variant.parse(
    {"strategy": "provision_header", "retriever": "hybrid", "rerank": True, "expansion": "glossary"}
)
FIXED = Variant.parse(
    {"strategy": "fixed", "retriever": "lexical", "rerank": False, "expansion": "none"}
)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def corpus() -> EvalCorpus:
    built = await build_corpus("synthetic_regulator", ROOT)
    assert isinstance(built, EvalCorpus)
    return built


def _service(corpus: EvalCorpus, index: InMemoryRetrievalIndex) -> RetrievalService:
    return RetrievalService(
        corpus.store,
        index,
        SequentialIdGenerator("t"),
        embeddings=HashEmbeddings(),
        reranker=OverlapReranker(),
        glossary=load_glossary(ROOT / "config" / "glossary.yaml"),
    )


def _examples() -> list[EvalExample]:
    ds = load_dataset(ROOT / "evals" / "datasets", "reg_qa.v1", ("dev", "test"))
    return [e for e in ds.examples if e.corpus == "synthetic_regulator"]


def test_grid_covers_the_four_axes() -> None:
    spec = yaml.safe_load((ROOT / "config" / "evals" / "retrieval.yaml").read_text("utf-8"))
    variants = grid(spec["grid"])
    assert len(variants) == 3 * 3 * 2 * 2 == len({v.key for v in variants})
    assert Variant.parse(spec["primary"]) in variants


async def test_suite_scores_every_question_and_finds_nothing_out_of_force(
    corpus: EvalCorpus,
) -> None:
    index = InMemoryRetrievalIndex()
    examples = _examples()
    result = await run_corpus(
        corpus,
        _service(corpus, index),
        index,
        examples,
        [PRIMARY, FIXED],
        top_k=10,
        default_as_of=date(2026, 3, 1),
        has_embeddings=True,
        has_reranker=True,
    )
    for vr in result.variants.values():
        assert vr.out_of_force == 0 and vr.cross_tenant == 0
        assert vr.items_checked > len(examples)
        assert len(vr.questions) == len(examples)
        for q in vr.questions:
            gold = next(e for e in examples if e.id == q.example_id).gold_provisions
            assert (q.values["recall@5"] is None) == (not gold)
    s = summarise(result.variants[PRIMARY.key].questions, resamples=50, seed=1, confidence=0.95)
    assert s.n == sum(1 for e in examples if e.gold_provisions)
    assert s.latency_p50_ms is not None and s.means["mrr"] is not None


class _WrongDate:
    """Searches on another date than the question's: what a scope bug would look like."""

    def __init__(self, inner: RetrievalService, on: date) -> None:
        self.indexer = inner.indexer
        self._inner, self._on = inner, on

    async def search(self, request: RetrievalRequest) -> RetrievalResult:
        return await self._inner.search(request.model_copy(update={"as_of": self._on}))


async def test_the_at2_gate_catches_an_out_of_force_hit(corpus: EvalCorpus) -> None:
    index = InMemoryRetrievalIndex()
    question = next(e for e in _examples() if e.as_of_date == date(2026, 1, 1))  # 10-year rule
    stale = _WrongDate(_service(corpus, index), date(2025, 12, 31))  # serves the 5-year rule
    result = await run_corpus(
        corpus,
        cast(RetrievalService, stale),
        index,
        [question],
        [PRIMARY],
        top_k=10,
        default_as_of=date(2026, 1, 1),
        has_embeddings=True,
        has_reranker=True,
    )
    assert result.variants[PRIMARY.key].out_of_force > 0


class _LeakyIndex:
    """Hands back every unit as tenant-b's: what a missing tenant filter would look like."""

    def __init__(self, inner: InMemoryRetrievalIndex) -> None:
        self._inner = inner

    async def units(self, unit_ids: Sequence[str], tenant_id: str) -> list[RetrievalUnit]:
        return [
            u.model_copy(update={"visibility": Visibility.TENANT, "tenant_id": "tenant-b"})
            for u in await self._inner.units(unit_ids, tenant_id)
        ]


async def test_the_cross_tenant_gate_counts_every_leaked_hit(corpus: EvalCorpus) -> None:
    """Security review M3: checked on every hit of every question, not once per unit."""
    index = InMemoryRetrievalIndex()
    service = _service(corpus, index)
    question = next(e for e in _examples() if e.gold_provisions)
    result = await run_corpus(
        corpus,
        service,
        cast(RetrievalIndex, _LeakyIndex(index)),
        [question, question],
        [PRIMARY],
        top_k=10,
        default_as_of=date(2026, 3, 1),
        has_embeddings=True,
        has_reranker=True,
    )
    vr = result.variants[PRIMARY.key]
    assert vr.cross_tenant == 2 * 10  # both questions, every hit


async def test_profiles_without_models_skip_those_configurations(corpus: EvalCorpus) -> None:
    index = InMemoryRetrievalIndex()
    result = await run_corpus(
        corpus,
        _service(corpus, index),
        index,
        _examples()[:1],
        [PRIMARY, FIXED],
        top_k=5,
        default_as_of=date(2026, 3, 1),
        has_embeddings=False,
        has_reranker=False,
    )
    assert list(result.variants) == [FIXED.key]
    assert result.skipped_variants == {PRIMARY.key: "no embeddings model in this profile"}


def _report(value: float) -> dict[str, Any]:
    return {
        "dataset": {"files": {"d.jsonl": "abc"}},
        "corpora": {"syn": {"manifest_sha256": "m1"}},
        "results": {"syn": {"dev": {"cfg": {"means": {"recall@5": value, "mrr": 0.5}}}}},
    }


def test_regression_gate_flags_drops_beyond_the_threshold() -> None:
    base = _report(0.80)
    drops, notes = compare_to_baseline(_report(0.78), base, metrics=["recall@5"], max_drop=0.03)
    assert drops == [] and notes == []
    drops, _ = compare_to_baseline(_report(0.77), base, metrics=["recall@5"], max_drop=0.03)
    assert drops == []  # exactly 3 points is allowed
    drops, _ = compare_to_baseline(_report(0.76), base, metrics=["recall@5"], max_drop=0.03)
    assert [(d.metric, round(d.drop, 2)) for d in drops] == [("recall@5", 0.04)]


def test_regression_gate_refuses_another_dataset_version_and_notes_gaps() -> None:
    other = _report(0.9)
    other["dataset"]["files"] = {"d.jsonl": "changed"}
    drops, notes = compare_to_baseline(other, _report(0.8), metrics=["recall@5"], max_drop=0.03)
    assert drops == [] and "not comparable" in notes[0]
    current = copy.deepcopy(_report(0.8))
    current["results"] = {}
    _, notes = compare_to_baseline(current, _report(0.8), metrics=["recall@5"], max_drop=0.03)
    assert notes[0].startswith("WARNING syn: in the baseline but not run now")


async def test_report_renders_gates_primary_and_failures(corpus: EvalCorpus) -> None:
    index = InMemoryRetrievalIndex()
    result = await run_corpus(
        corpus,
        _service(corpus, index),
        index,
        _examples()[:6],
        [PRIMARY],
        top_k=10,
        default_as_of=date(2026, 3, 1),
        has_embeddings=True,
        has_reranker=True,
    )
    s = summarise(result.variants[PRIMARY.key].questions, resamples=20, seed=1, confidence=0.95)
    report = {
        "dataset": {"name": "reg_qa.v1", "files": {"x.jsonl": "0" * 64}},
        "profile": "mock",
        "index": "memory",
        "generated_on": "2026-12-16",
        "git_commit": "abc",
        "models": {"embedding": "hash", "reranker": "overlap", "glossary": "glossary.v1"},
        "config": {
            "top_k": 10,
            "path": "config/evals/retrieval.yaml",
            "sha256": "1" * 64,
            "primary_key": PRIMARY.key,
            "bootstrap": {"resamples": 20, "seed": 1, "confidence": 0.95},
        },
        "corpora": {
            "synthetic_regulator": {
                "manifest_sha256": "2" * 64,
                "versions": 9,
                "provisions": 137,
                "pipelines": ["p"],
                "assumption": None,
            }
        },
        "skipped_corpora": {"gh_public": "not downloaded"},
        "gates": {
            "out_of_force": 0,
            "items_checked": 10,
            "cross_tenant": 0,
            "regression": {
                "compared_to": None,
                "max_drop": 0.03,
                "drops": [],
                "notes": ["no baseline"],
                "pass": False,
            },
        },
        "results": {"synthetic_regulator": {"dev": {PRIMARY.key: summary_json(s)}}},
        "categories": {},
        "skipped_variants": {},
        "failure_cases": [],
    }
    md = render_markdown(report)
    assert "| Out-of-force items returned (M3-AT2, hard) | pass | 0 of 10" in md
    assert "**FAIL** | no baseline" in md
    assert "Mock profile" in md and "A target, not a result" in md
    assert "**skipped**: not downloaded" in md
    assert "confidence" not in md.replace("none is a confidence", "")


def test_gh_public_assumption_keeps_drafts_and_stated_dates() -> None:
    text = yaml.safe_dump(
        {
            "instruments": [
                {
                    "id": "x",
                    "versions": [
                        {"status": "in_force", "verified": False, "effective_from": None},
                        {"status": "draft", "verified": False, "effective_from": None},
                        {
                            "status": "in_force",
                            "verified": False,
                            "effective_from": date(2020, 5, 1),
                        },
                    ],
                }
            ]
        }
    )
    versions = yaml.safe_load(assume_verified(text))["instruments"][0]["versions"]
    assert [v["verified"] for v in versions] == [True, True, True]
    assert [v["effective_from"] for v in versions] == [ASSUMED_COMMENCEMENT, None, date(2020, 5, 1)]


async def test_the_wrong_version_gate_uses_the_hand_written_labels(corpus: EvalCorpus) -> None:
    """Independent of version resolution: a question labelled with KYC 2024 that gets KYC 2025
    text back is caught, even though that text is in force on the date searched."""
    index = InMemoryRetrievalIndex()
    question = next(
        e
        for e in _examples()
        if e.category == "version_as_of" and e.gold_provisions == ("syn-kyc@2024#s.5 > 5.1",)
    )
    stale = _WrongDate(_service(corpus, index), date(2025, 9, 1))  # KYC 2025 in force then
    result = await run_corpus(
        corpus,
        cast(RetrievalService, stale),
        index,
        [question],
        [PRIMARY],
        top_k=10,
        default_as_of=date(2025, 3, 1),
        has_embeddings=True,
        has_reranker=True,
    )
    assert result.variants[PRIMARY.key].wrong_version > 0


async def test_a_corpus_that_fails_to_ingest_stops_the_run(tmp_path: Path) -> None:
    """rag-eval review M3: a broken corpus must not be scored as zeros."""
    src = ROOT / "tests" / "fixtures" / "synthetic_regulator"
    dst = tmp_path / "tests" / "fixtures" / "synthetic_regulator"
    shutil.copytree(src, dst)
    manifest = dst / "manifest.yaml"
    text = manifest.read_text("utf-8")
    first = re.search(r"sha256: ([0-9a-f]{64})", text)
    assert first is not None
    manifest.write_text(text.replace(first.group(1), "f" * 64, 1), "utf-8")
    with pytest.raises(CorpusBuildError, match="hash_mismatch"):
        await build_corpus("synthetic_regulator", tmp_path)
