"""Reciprocal Rank Fusion (Cormack et al., 2009): score(d) = Σ_lists 1 / (k + rank_d).

Only ranks are used, so BM25 and cosine scores never need to be on the same scale. The fused
score orders results; it is not a confidence (INV-09).

Ties are broken deterministically: higher fused score, then the better (smaller) best rank in
any list, then unit ID.
"""

from __future__ import annotations

from collections.abc import Sequence


def rrf(ranked_lists: Sequence[Sequence[str]], k: int = 60) -> list[tuple[str, float]]:
    """Fuse ranked ID lists (best first). An ID repeated within one list counts once, at its
    first position. Returns (id, fused score), best first."""
    if k < 1:
        msg = "k must be >= 1"
        raise ValueError(msg)
    scores: dict[str, float] = {}
    best: dict[str, int] = {}
    for ranked in ranked_lists:
        seen: set[str] = set()
        for position, item in enumerate(ranked, start=1):
            if item in seen:
                continue
            seen.add(item)
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position)
            best[item] = min(best.get(item, position), position)
    return sorted(scores.items(), key=lambda kv: (-kv[1], best[kv[0]], kv[0]))
