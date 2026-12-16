"""Retrieval metric functions (EVALUATION_PLAN "Metrics"; M3-AT5). Pure and dependency-free.

Gold labels are chunking-independent references `INSTRUMENT@version#path` (e.g.
`syn-kyc@2025#s.6 > 6.2`). A retrieved unit is relevant to a gold reference when one of the
provisions it covers is that provision or one of its descendants, so a gold `s.29` is found by
a unit holding `s.29 > (2)`, while a unit holding only the heading `s.29` of a gold
`s.29 > (2)` is not.

Conventions, all unit-tested:
* A question with no gold references has no retrieval metrics (`None`), and is left out of
  averages: whether the system abstains is measured at answer level (M4), not here.
* Each gold reference counts once: a second unit covering the same provision adds nothing.
* nDCG uses binary gain per rank: 1 when the unit covers at least one gold reference not
  covered higher up, else 0. The ideal ranking finds one new gold reference per rank.
* Ranked lists come from the pipeline already ordered (ties broken there), so the metrics see
  no ties in rank; ties in *value* across configurations are reported as they are.
"""

from __future__ import annotations

import math
import random
from collections.abc import Collection, Sequence


def covers(provision_key: str, gold: str) -> bool:
    """`provision_key` is `INSTRUMENT@version#path` of one provision a unit covers."""
    key, _, path = provision_key.partition("#")
    gold_key, _, gold_path = gold.partition("#")
    return key == gold_key and (path == gold_path or path.startswith(gold_path + " > "))


def relevant_golds(unit_provisions: Collection[str], golds: Collection[str]) -> frozenset[str]:
    """The gold references a retrieved unit covers."""
    return frozenset(g for g in golds if any(covers(p, g) for p in unit_provisions))


def first_ranks(ranked: Sequence[Collection[str]], golds: Collection[str]) -> dict[str, int | None]:
    """1-based rank at which each gold reference is first covered (None: not retrieved).

    `ranked[i]` holds the gold references covered by the unit at rank i+1."""
    found: dict[str, int | None] = dict.fromkeys(golds)
    for rank, covered in enumerate(ranked, start=1):
        for g in covered:
            if g in found and found[g] is None:
                found[g] = rank
    return found


def recall_at_k(ranked: Sequence[Collection[str]], golds: Collection[str], k: int) -> float | None:
    if not golds:
        return None
    ranks = first_ranks(ranked, golds)
    return sum(1 for r in ranks.values() if r is not None and r <= k) / len(ranks)


def reciprocal_rank(ranked: Sequence[Collection[str]], golds: Collection[str]) -> float | None:
    if not golds:
        return None
    wanted = set(golds)
    for rank, covered in enumerate(ranked, start=1):
        if wanted.intersection(covered):
            return 1 / rank
    return 0.0


def ndcg_at_k(ranked: Sequence[Collection[str]], golds: Collection[str], k: int) -> float | None:
    if not golds:
        return None
    wanted = set(golds)
    seen: set[str] = set()
    dcg = 0.0
    for i, covered in enumerate(ranked[:k]):
        new = wanted.intersection(covered) - seen
        if new:
            dcg += 1 / math.log2(i + 2)
            seen |= new
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(wanted), k)))
    return dcg / ideal


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear interpolation between closest ranks (numpy's default), q in [0, 100]."""
    if not values:
        return None
    if not 0 <= q <= 100:
        msg = "q must be between 0 and 100"
        raise ValueError(msg)
    return _interpolate(sorted(values), q)


def _interpolate(ordered: Sequence[float], q: float) -> float:
    pos = (len(ordered) - 1) * q / 100
    low = math.floor(pos)
    high = math.ceil(pos)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def bootstrap_ci(
    values: Sequence[float], *, resamples: int, seed: int, confidence: float = 0.95
) -> tuple[float, float] | None:
    """Percentile bootstrap interval for the mean. Seeded, so a report is reproducible.

    Small samples give wide intervals; that is the point of reporting them."""
    if not values:
        return None
    if resamples < 1 or not 0 < confidence < 1:
        msg = "resamples must be positive and confidence in (0, 1)"
        raise ValueError(msg)
    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    n = len(values)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(resamples))
    tail = (1 - confidence) / 2 * 100
    return _interpolate(means, tail), _interpolate(means, 100 - tail)
