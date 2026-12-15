"""M3-AT5 (RRF half): Reciprocal Rank Fusion against hand-computed cases."""

from __future__ import annotations

import pytest

from financial_docs_copilot.services.retrieval.fusion import rrf


def test_two_lists_hand_computed() -> None:
    # k=60. a: 1/61 + 1/62; b: 1/62 + 1/61; c: 1/63; d: 1/63.
    fused = rrf([["a", "b", "c"], ["b", "a", "d"]], k=60)
    ids = [i for i, _ in fused]
    scores = dict(fused)
    assert scores["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert scores["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["c"] == pytest.approx(1 / 63)
    # a and b tie on score and best rank (1): broken by ID. c and d tie: broken by ID.
    assert ids == ["a", "b", "c", "d"]


def test_item_in_both_lists_beats_item_first_in_one() -> None:
    # x: 1/61 only. y: 1/62 + 1/62 = 2/62 > 1/61.
    ids = [i for i, _ in rrf([["x", "y"], ["z", "y"]], k=60)]
    assert ids[0] == "y"


def test_score_tie_broken_by_best_rank_before_id() -> None:
    # k=1: "b" at rank 1 in one list = 1/2; "a" at rank 3 in two lists = 1/4 + 1/4 = 1/2.
    fused = rrf([["b", "x", "a"], ["y", "z", "a"]], k=1)
    scores = dict(fused)
    assert scores["a"] == pytest.approx(scores["b"])
    ids = [i for i, _ in fused]
    assert ids.index("b") < ids.index("a")  # best rank 1 beats best rank 3, despite the ID


def test_duplicates_within_a_list_count_once() -> None:
    assert dict(rrf([["a", "a", "b"]], k=60))["a"] == pytest.approx(1 / 61)
    assert dict(rrf([["a", "a", "b"]], k=60))["b"] == pytest.approx(1 / 63)


@pytest.mark.parametrize("lists", [[], [[]], [[], []]])
def test_empty_inputs_give_empty_output(lists: list[list[str]]) -> None:
    assert rrf(lists) == []


def test_single_list_keeps_its_order() -> None:
    assert [i for i, _ in rrf([["c", "a", "b"]])] == ["c", "a", "b"]


def test_k_must_be_positive() -> None:
    with pytest.raises(ValueError, match="k must be"):
        rrf([["a"]], k=0)
