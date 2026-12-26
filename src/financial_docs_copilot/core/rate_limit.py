"""A per-person request limit (API_CONTRACTS: rate-limit `ask`).

Sliding one-minute window, in this process only: with several app copies, each counts its own.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

WINDOW_SECONDS = 60.0
MAX_TRACKED = 10_000


class RateLimiter:
    def __init__(self, per_minute: int, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._limit = per_minute
        self._monotonic = monotonic
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def allow(self, tenant_id: str, user_id: str) -> bool:
        now = self._monotonic()
        if len(self._hits) > MAX_TRACKED:
            self._hits = {k: h for k, h in self._hits.items() if h and now - h[-1] < WINDOW_SECONDS}
        hits = self._hits.setdefault((tenant_id, user_id), deque())
        while hits and now - hits[0] >= WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        return True
