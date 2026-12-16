"""Retrieval suite: runs the ablation grid over `reg_qa`, scores it, and applies the gates.

Hard gates (EVALUATION_PLAN "Gates"; exit code non-zero when broken):
* **Out of force = 0 (M3-AT2).** Every hit and context item, in every configuration, must be
  served as itself by the agent tools' reader (`KnowledgeCorpusReader.provision`) on the
  question's date. This is independent of the index and its in-query filtering, but it shares
  the version-resolution rules with search, so it can't catch a bug in those rules. For fixed
  windows every provision a window touches must be in force.
* **Wrong version on date questions = 0.** For `version_as_of` questions, no hit may come from
  another version of a gold reference's instrument. The expected versions are the hand-written
  gold labels, so this one is independent of the resolution code.
* **Cross-tenant leakage = 0.** No item from another tenant's units. M3 indexes only public
  units, so this is 0 by construction until M6 adds policy units; it's checked anyway.

Regression gate (M3-AT7): against the committed baseline for the same profile and dataset
version, no primary metric of any configuration may drop by more than `max_drop`.

Scores order results and are never shown as confidence (INV-09). Questions are dataset text,
not tenant data; nothing here logs document text (INV-15).
"""

from __future__ import annotations

import itertools
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from financial_docs_copilot.domain.retrieval import (
    ExpansionKind,
    RetrievalConfig,
    RetrievalRequest,
    RetrieverKind,
    UnitStrategy,
)
from financial_docs_copilot.evals import metrics as m
from financial_docs_copilot.evals.corpora import EvalCorpus
from financial_docs_copilot.evals.datasets import EvalExample
from financial_docs_copilot.ports.corpus_reader import ProvisionView
from financial_docs_copilot.ports.retrieval import RetrievalIndex
from financial_docs_copilot.services.corpus_reader import KnowledgeCorpusReader
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService

METRICS = ("recall@1", "recall@3", "recall@5", "recall@10", "mrr", "ndcg@10")


@dataclass(frozen=True)
class Variant:
    strategy: UnitStrategy
    retriever: RetrieverKind
    rerank: bool
    expansion: ExpansionKind

    @property
    def key(self) -> str:
        return "/".join(
            (
                self.strategy.value,
                self.retriever.value,
                "rerank" if self.rerank else "no-rerank",
                self.expansion.value,
            )
        )

    def config(self, top_k: int) -> RetrievalConfig:
        return RetrievalConfig(
            strategy=self.strategy,
            retriever=self.retriever,
            rerank=self.rerank,
            expansion=self.expansion,
            top_k=top_k,
        )

    @classmethod
    def parse(cls, data: dict[str, Any]) -> Variant:
        return cls(
            UnitStrategy(data["strategy"]),
            RetrieverKind(data["retriever"]),
            bool(data["rerank"]),
            ExpansionKind(data["expansion"]),
        )


def grid(spec: dict[str, list[Any]]) -> list[Variant]:
    combos = itertools.product(
        spec["strategy"], spec["retriever"], spec["rerank"], spec["expansion"]
    )
    return [
        Variant(UnitStrategy(s), RetrieverKind(r), bool(k), ExpansionKind(e))
        for s, r, k, e in combos
    ]


@dataclass(frozen=True)
class Retrieved:
    rank: int
    provision_key: str  # the unit's main provision, as INSTRUMENT@version#path
    heading: str | None


@dataclass
class QuestionResult:
    example_id: str
    split: str
    category: str
    values: dict[str, float | None]
    latency_ms: float
    top: tuple[Retrieved, ...]


@dataclass
class VariantResult:
    variant: Variant
    questions: list[QuestionResult] = field(default_factory=list)
    out_of_force: int = 0
    cross_tenant: int = 0
    wrong_version: int = 0
    items_checked: int = 0


@dataclass
class CorpusResult:
    corpus: str
    variants: dict[str, VariantResult]
    skipped_variants: dict[str, str]


class _ForceChecker:
    """The AT2 check, cached per (provision, date): the reader recomputes scope per call."""

    def __init__(self, reader: KnowledgeCorpusReader) -> None:
        self._reader = reader
        self._cache: dict[tuple[str, date], ProvisionView | None] = {}

    async def served(self, provision_id: str, as_of: date) -> ProvisionView | None:
        key = (provision_id, as_of)
        if key not in self._cache:
            self._cache[key] = await self._reader.provision(provision_id, as_of)
        return self._cache[key]


async def run_corpus(
    corpus: EvalCorpus,
    service: RetrievalService,
    index: RetrievalIndex,
    examples: Sequence[EvalExample],
    variants: Sequence[Variant],
    *,
    top_k: int,
    default_as_of: date,
    has_embeddings: bool,
    has_reranker: bool,
) -> CorpusResult:
    checker = _ForceChecker(KnowledgeCorpusReader(corpus.store))
    results: dict[str, VariantResult] = {}
    skipped: dict[str, str] = {}
    for strategy in {v.strategy for v in variants}:
        await service.indexer.ensure_indexed(strategy)  # embed before timing anything
    unit_keys: dict[str, tuple[str, ...]] = {}
    for variant in variants:
        if variant.retriever is not RetrieverKind.LEXICAL and not has_embeddings:
            skipped[variant.key] = "no embeddings model in this profile"
            continue
        if variant.rerank and not has_reranker:
            skipped[variant.key] = "no reranker in this profile"
            continue
        vr = VariantResult(variant)
        for ex in examples:
            as_of = ex.as_of_date or default_as_of
            started = time.perf_counter()
            result = await service.search(
                RetrievalRequest(
                    query=ex.question,
                    as_of=as_of,
                    tenant_id=ex.tenant_id,
                    config=variant.config(top_k),
                )
            )
            wall_ms = (time.perf_counter() - started) * 1000
            # Cross-tenant gate, on every hit of every question: a returned unit the asking
            # tenant may not see (the by-ID read filters by tenant in the query) is a leak.
            hit_ids = [h.unit_id for h in result.hits if h.unit_id]
            visible = {u.id: u for u in await index.units(hit_ids, ex.tenant_id)}
            for uid in hit_ids:
                unit = visible.get(uid)
                if unit is None or unit.tenant_id not in (None, ex.tenant_id):
                    vr.cross_tenant += 1
                elif uid not in unit_keys:
                    unit_keys[uid] = tuple(corpus.provision_key(p) for p in unit.provision_ids)
            # AT2: independent in-force check of everything returned
            for item in (*result.hits, *result.context):
                p = item.evidence.provenance
                served = await checker.served(p.provision_id, as_of)
                vr.items_checked += 1
                if (
                    served is None
                    or served.version_id != p.version_id
                    or (
                        variant.strategy is not UnitStrategy.FIXED
                        and (item.evidence.text not in served.text)
                    )
                ):
                    vr.out_of_force += 1
            if variant.strategy is UnitStrategy.FIXED:
                for unit in visible.values():
                    for pid in unit.provision_ids:
                        if await checker.served(pid, as_of) is None:
                            vr.out_of_force += 1
            golds = ex.gold_provisions
            if ex.category == "version_as_of" and golds:
                gold_versions = {g.partition("#")[0] for g in golds}
                gold_instruments = {v.partition("@")[0] for v in gold_versions}
                for h in result.hits:
                    key = corpus.keys[h.evidence.provenance.version_id]
                    if key.partition("@")[0] in gold_instruments and key not in gold_versions:
                        vr.wrong_version += 1
            ranked = [
                m.relevant_golds(unit_keys.get(h.unit_id or "", ()), golds) for h in result.hits
            ]
            vr.questions.append(
                QuestionResult(
                    example_id=ex.id,
                    split=ex.split,
                    category=ex.category,
                    values={
                        "recall@1": m.recall_at_k(ranked, golds, 1),
                        "recall@3": m.recall_at_k(ranked, golds, 3),
                        "recall@5": m.recall_at_k(ranked, golds, 5),
                        "recall@10": m.recall_at_k(ranked, golds, 10),
                        "mrr": m.reciprocal_rank(ranked, golds),
                        "ndcg@10": m.ndcg_at_k(ranked, golds, 10),
                    },
                    latency_ms=wall_ms,
                    top=tuple(
                        Retrieved(
                            rank=h.rank,
                            provision_key=corpus.provision_key(h.evidence.provenance.provision_id),
                            heading=h.heading,
                        )
                        for h in result.hits[:3]
                    ),
                )
            )
        results[variant.key] = vr
    return CorpusResult(corpus=corpus.name, variants=results, skipped_variants=skipped)


@dataclass(frozen=True)
class Summary:
    n: int  # questions with gold references (scored)
    searches: int
    means: dict[str, float | None]
    cis: dict[str, tuple[float, float] | None]
    latency_p50_ms: float | None
    latency_p95_ms: float | None


def summarise(
    questions: Sequence[QuestionResult], *, resamples: int, seed: int, confidence: float
) -> Summary:
    means: dict[str, float | None] = {}
    cis: dict[str, tuple[float, float] | None] = {}
    scored = 0
    for name in METRICS:
        values = [v for q in questions if (v := q.values[name]) is not None]
        scored = len(values)
        means[name] = m.mean(values)
        cis[name] = m.bootstrap_ci(values, resamples=resamples, seed=seed, confidence=confidence)
    latencies = [q.latency_ms for q in questions]
    return Summary(
        n=scored,
        searches=len(questions),
        means=means,
        cis=cis,
        latency_p50_ms=m.percentile(latencies, 50),
        latency_p95_ms=m.percentile(latencies, 95),
    )


def by_split(vr: VariantResult) -> dict[str, list[QuestionResult]]:
    out: dict[str, list[QuestionResult]] = defaultdict(list)
    for q in vr.questions:
        out[q.split].append(q)
    return dict(out)


@dataclass(frozen=True)
class RegressionFinding:
    corpus: str
    split: str
    variant: str
    metric: str
    baseline: float
    current: float

    @property
    def drop(self) -> float:
        return self.baseline - self.current


def compare_to_baseline(
    current: dict[str, Any], baseline: dict[str, Any], *, metrics: Sequence[str], max_drop: float
) -> tuple[list[RegressionFinding], list[str]]:
    """Compare two JSON reports' `results` sections. Returns the drops beyond `max_drop` and
    notes on what couldn't be compared (a missing corpus, a changed dataset)."""
    notes: list[str] = []
    if current["dataset"]["files"] != baseline["dataset"]["files"]:
        notes.append(
            "dataset files differ from the baseline's: not comparable, regenerate the baseline"
        )
        return [], notes
    drops: list[RegressionFinding] = []
    for corpus, splits in baseline["results"].items():
        if corpus not in current["results"]:
            notes.append(
                f"WARNING {corpus}: in the baseline but not run now (skipped); the regression "
                "gate covers only the corpora that ran"
            )
            continue
        if (
            baseline["corpora"][corpus]["manifest_sha256"]
            != current["corpora"][corpus]["manifest_sha256"]
        ):
            notes.append(f"{corpus}: corpus manifest changed since the baseline")
        for split, variants in splits.items():
            for key, summary in variants.items():
                now = current["results"][corpus].get(split, {}).get(key)
                if now is None:
                    notes.append(f"{corpus}/{split}/{key}: not run now")
                    continue
                for metric in metrics:
                    before, after = summary["means"].get(metric), now["means"].get(metric)
                    if before is None or after is None:
                        continue
                    if before - after > max_drop + 1e-9:
                        drops.append(RegressionFinding(corpus, split, key, metric, before, after))
    return drops, notes
