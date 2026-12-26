"""In-process run events for `GET /runs/{id}/events` (SSE).

Events carry node names, statuses and IDs only (INV-15). History is kept per run in this process
(the most recent `MAX_RUNS_TRACKED` runs), so a late subscriber still sees the whole run. After a
restart, the API falls back to the stored status. A stream ends when the run pauses for a human
or finishes.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from pydantic import JsonValue

from financial_docs_copilot.domain.runs import TERMINAL_RUN_STATUSES

Event = dict[str, JsonValue]
MAX_EVENTS_PER_RUN = 1000
MAX_RUNS_TRACKED = 500  # oldest runs' histories are forgotten first (bounded memory)
STREAM_END_STATUSES = TERMINAL_RUN_STATUSES | {"awaiting_human"}


def ends_stream(event: Event) -> bool:
    return event.get("type") == "status" and event.get("status") in STREAM_END_STATUSES


class RunEventBus:
    def __init__(self) -> None:
        self._history: dict[str, list[Event]] = {}
        self._changed: dict[str, asyncio.Event] = {}

    def has_history(self, run_id: str) -> bool:
        return run_id in self._history

    def publish(self, run_id: str, event: Event) -> None:
        if run_id not in self._history and len(self._history) >= MAX_RUNS_TRACKED:
            oldest = next(iter(self._history))  # dicts keep insertion order
            del self._history[oldest]
        history = self._history.setdefault(run_id, [])
        if len(history) >= MAX_EVENTS_PER_RUN:
            del history[0]
        history.append({"seq": (history[-1]["seq"] if history else 0) + 1, **event})  # type: ignore[operator]
        signal = self._changed.pop(run_id, None)
        if signal is not None:
            signal.set()

    async def subscribe(self, run_id: str, after: int = 0) -> AsyncIterator[Event]:
        """Yield events with `seq > after` until the next pause or the end of the run."""
        seen = after
        while True:
            for event in list(self._history.get(run_id, [])):
                seq = event["seq"]
                if isinstance(seq, int) and seq > seen:
                    seen = seq
                    yield event
                    if ends_stream(event):
                        return
            # The subscriber may have been slow to take an event, and more were published since:
            # their signal has already fired, so look again before waiting for the next one.
            history = self._history.get(run_id)
            latest = history[-1]["seq"] if history else 0
            if isinstance(latest, int) and latest > seen:
                continue
            signal = self._changed.setdefault(run_id, asyncio.Event())
            await signal.wait()
