"""The committed reg_qa.v1 dataset: schema, split hygiene, plan minimums, gold references."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from financial_docs_copilot.evals.corpora import EvalCorpus, build_corpus
from financial_docs_copilot.evals.datasets import DatasetError, load_dataset

ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.anyio
DATASETS = ROOT / "evals" / "datasets"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_reg_qa_v1_loads_and_meets_the_plan_minimums() -> None:
    ds = load_dataset(DATASETS, "reg_qa.v1", ("dev", "test"))
    cats = Counter(e.category for e in ds.examples)
    assert len(ds.examples) >= 60
    assert cats["lookup"] + cats["paraphrase"] + cats["definition"] >= 30
    assert cats["multi_hop"] >= 10
    assert cats["version_as_of"] >= 10
    assert cats["no_answer"] >= 10
    assert {e.split for e in ds.examples} == {"dev", "test"}
    for e in ds.examples:
        assert e.as_of_date is not None  # every question pins its date
        assert bool(e.gold_provisions) == (e.expected_behavior == "answer"), e.id


def test_no_question_text_sits_in_both_splits() -> None:
    """Same-question pairs on two dates stay in one split, so test can't leak from dev."""
    ds = load_dataset(DATASETS, "reg_qa.v1", ("dev", "test"))
    splits: dict[str, set[str]] = {}
    for e in ds.examples:
        splits.setdefault(e.question.casefold(), set()).add(e.split)
    assert all(len(s) == 1 for s in splits.values())


async def test_synthetic_gold_references_exist() -> None:
    corpus = await build_corpus("synthetic_regulator", ROOT)
    assert isinstance(corpus, EvalCorpus)
    keys = {corpus.provision_key(p) for p in corpus.paths}
    ds = load_dataset(DATASETS, "reg_qa.v1", ("dev", "test"))
    golds = [g for e in ds.examples if e.corpus == "synthetic_regulator" for g in e.gold_provisions]
    assert golds and set(golds) <= keys


def _write(tmp: Path, split: str, rows: list[dict[str, object]]) -> None:
    (tmp / f"d.v1.{split}.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )


ROW: dict[str, object] = {
    "id": "q-001",
    "split": "dev",
    "category": "lookup",
    "tenant_id": "t",
    "question": "q?",
    "expected_behavior": "answer",
    "gold_provisions": ["a@1#s.1"],
}


def test_split_mismatch_is_refused(tmp_path: Path) -> None:
    _write(tmp_path, "test", [ROW])
    with pytest.raises(DatasetError, match="split is 'dev'"):
        load_dataset(tmp_path, "d.v1", ("test",))


def test_duplicate_ids_across_splits_are_refused(tmp_path: Path) -> None:
    _write(tmp_path, "dev", [ROW])
    _write(tmp_path, "test", [{**ROW, "split": "test"}])
    with pytest.raises(DatasetError, match="duplicate example ids: q-001"):
        load_dataset(tmp_path, "d.v1", ("dev", "test"))


@pytest.mark.parametrize(
    "change",
    [{"gold_provisions": ["no-hash"]}, {"surprise": 1}, {"id": "Bad"}, {"category": "other"}],
)
def test_malformed_lines_fail_loudly(tmp_path: Path, change: dict[str, object]) -> None:
    _write(tmp_path, "dev", [{**ROW, **change}])
    with pytest.raises(DatasetError, match="line 1"):
        load_dataset(tmp_path, "d.v1", ("dev",))


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="cannot read"):
        load_dataset(tmp_path, "d.v1", ("dev",))
