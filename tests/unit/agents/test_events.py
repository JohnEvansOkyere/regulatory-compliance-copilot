"""Run event bus: ordering and bounded memory."""

from __future__ import annotations

import asyncio

import pytest

from financial_docs_copilot.agents.events import MAX_RUNS_TRACKED, RunEventBus


def test_history_is_bounded_and_forgets_the_oldest_run_first() -> None:
    bus = RunEventBus()
    for n in range(MAX_RUNS_TRACKED + 5):
        bus.publish(f"run-{n}", {"type": "status", "status": "running"})
    assert not bus.has_history("run-0")
    assert not bus.has_history("run-4")
    assert bus.has_history("run-5")
    assert bus.has_history(f"run-{MAX_RUNS_TRACKED + 4}")


@pytest.mark.anyio
async def test_a_slow_subscriber_does_not_miss_the_end() -> None:
    """Events published while the subscriber is busy with an earlier one still arrive (found by
    the M4 stream test: the stream used to wait forever)."""
    bus = RunEventBus()
    bus.publish("r", {"type": "status", "status": "running"})
    seen = []

    async def read() -> None:
        async for event in bus.subscribe("r"):
            if not seen:
                bus.publish("r", {"type": "status", "status": "completed"})
            seen.append(event["status"])

    await asyncio.wait_for(read(), timeout=2)
    assert seen == ["running", "completed"]
