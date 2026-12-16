"""Every gh_public gold reference in reg_qa.v1 names a provision the real corpus actually
builds (rag-eval review M3: a typo would score 0 forever; a parser change would silently move
a path). Skips without the downloaded originals."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from financial_docs_copilot.evals.corpora import EvalCorpus, Skipped, build_corpus
from financial_docs_copilot.evals.datasets import load_dataset

pytestmark = pytest.mark.realcorpus

ROOT = Path(__file__).resolve().parents[2]


def test_gh_public_gold_references_exist_in_the_built_corpus() -> None:
    built = asyncio.run(build_corpus("gh_public", ROOT))
    if isinstance(built, Skipped):
        pytest.skip(built.reason)
    assert isinstance(built, EvalCorpus)
    keys = {built.provision_key(p) for p in built.paths}
    ds = load_dataset(ROOT / "evals" / "datasets", "reg_qa.v1", ("dev", "test"))
    golds = {g for e in ds.examples if e.corpus == "gh_public" for g in e.gold_provisions}
    assert golds, "no gh_public gold references"
    assert sorted(golds - keys) == []
