"""Run event bus: ordering and bounded memory."""

from __future__ import annotations

from financial_docs_copilot.agents.events import MAX_RUNS_TRACKED, RunEventBus


def test_history_is_bounded_and_forgets_the_oldest_run_first() -> None:
    bus = RunEventBus()
    for n in range(MAX_RUNS_TRACKED + 5):
        bus.publish(f"run-{n}", {"type": "status", "status": "running"})
    assert not bus.has_history("run-0")
    assert not bus.has_history("run-4")
    assert bus.has_history("run-5")
    assert bus.has_history(f"run-{MAX_RUNS_TRACKED + 4}")
