"""M3-AT5: every metric function against hand-computed cases, including empty gold sets,
duplicates and one unit covering several gold references. (RRF ties: test_fusion.py.)"""

from __future__ import annotations

import math

import pytest

from financial_docs_copilot.evals import metrics as m

L2_3 = 1 / math.log2(3)  # discount at rank 2 ≈ 0.6309
L2_4 = 1 / math.log2(4)  # discount at rank 3 = 0.5


@pytest.mark.parametrize(
    ("provision", "gold", "expected"),
    [
        ("k@1#s.29 > (2)", "k@1#s.29", True),  # descendant of the gold provision
        ("k@1#s.29", "k@1#s.29", True),
        ("k@1#s.29", "k@1#s.29 > (2)", False),  # a heading alone doesn't hold the gold text
        ("k@1#s.2 > (1)", "k@1#s.29", False),  # no prefix trap: s.2 isn't inside s.29
        ("k@1#s.29 > (2)", "k@2#s.29", False),  # another version
        ("j@1#s.29", "k@1#s.29", False),
    ],
)
def test_covers(provision: str, gold: str, expected: bool) -> None:
    assert m.covers(provision, gold) is expected


def test_relevant_golds_of_a_window_spanning_provisions() -> None:
    unit = ["k@1#s.1 > (1)", "k@1#s.1 > (2)", "k@1#s.2"]
    assert m.relevant_golds(unit, ["k@1#s.1", "k@1#s.2 > (a)", "k@1#s.3"]) == {"k@1#s.1"}


def test_hand_computed_ranking() -> None:
    ranked = [set(), {"a"}, {"b"}, set()]
    golds = ["a", "b", "c"]
    assert m.first_ranks(ranked, golds) == {"a": 2, "b": 3, "c": None}
    assert m.recall_at_k(ranked, golds, 1) == 0
    assert m.recall_at_k(ranked, golds, 3) == pytest.approx(2 / 3)
    assert m.recall_at_k(ranked, golds, 10) == pytest.approx(2 / 3)
    assert m.reciprocal_rank(ranked, golds) == 0.5
    assert m.ndcg_at_k(ranked, golds, 10) == pytest.approx((L2_3 + L2_4) / (1 + L2_3 + L2_4))
    assert m.ndcg_at_k(ranked, golds, 2) == pytest.approx(L2_3 / (1 + L2_3))


def test_empty_gold_set_has_no_metrics() -> None:
    ranked = [{"x"}]
    assert m.recall_at_k(ranked, [], 5) is None
    assert m.reciprocal_rank(ranked, []) is None
    assert m.ndcg_at_k(ranked, [], 10) is None


def test_nothing_retrieved_scores_zero() -> None:
    assert m.recall_at_k([], ["a"], 5) == 0
    assert m.reciprocal_rank([set(), set()], ["a"]) == 0
    assert m.ndcg_at_k([], ["a"], 10) == 0


def test_a_gold_reference_counts_once() -> None:
    ranked = [{"a"}, {"a"}]  # two units of the same provision
    assert m.recall_at_k(ranked, ["a", "b"], 10) == 0.5
    assert m.ndcg_at_k(ranked, ["a", "b"], 10) == pytest.approx(1 / (1 + L2_3))
    assert m.ndcg_at_k([{"a"}], ["a"], 10) == 1


def test_one_unit_covering_two_golds_gets_binary_gain() -> None:
    ranked = [{"a", "b"}]
    assert m.recall_at_k(ranked, ["a", "b"], 1) == 1
    assert m.reciprocal_rank(ranked, ["a", "b"]) == 1
    assert m.ndcg_at_k(ranked, ["a", "b"], 10) == pytest.approx(1 / (1 + L2_3))


def test_tied_values_across_configurations_average_plainly() -> None:
    assert m.mean([0.5, 0.5]) == 0.5
    assert m.mean([]) is None


def test_percentile_interpolates() -> None:
    assert m.percentile([4, 1, 3, 2], 50) == 2.5
    assert m.percentile([1, 2, 3, 4], 95) == pytest.approx(3.85)
    assert m.percentile([7], 95) == 7
    assert m.percentile([], 50) is None
    with pytest.raises(ValueError, match="between 0 and 100"):
        m.percentile([1], 101)


def test_bootstrap_is_seeded_and_brackets_the_mean() -> None:
    values = [0.0, 1.0, 1.0, 0.5, 0.0, 1.0, 0.25, 1.0]
    a = m.bootstrap_ci(values, resamples=500, seed=7)
    b = m.bootstrap_ci(values, resamples=500, seed=7)
    assert a == b and a is not None
    assert a[0] <= sum(values) / len(values) <= a[1]
    assert 0 <= a[0] < a[1] <= 1
    assert m.bootstrap_ci([0.4] * 5, resamples=100, seed=1) == pytest.approx((0.4, 0.4))
    assert m.bootstrap_ci([], resamples=100, seed=1) is None
    with pytest.raises(ValueError, match="resamples"):
        m.bootstrap_ci([1.0], resamples=0, seed=1)
