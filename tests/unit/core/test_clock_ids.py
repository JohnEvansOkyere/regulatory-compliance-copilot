"""Deterministic Clock / IdGenerator implementations used to keep tests reproducible."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from financial_docs_copilot.core.clock import Clock, FixedClock, SystemClock
from financial_docs_copilot.core.ids import IdGenerator, SequentialIdGenerator, UuidGenerator


def test_system_clock_is_utc_aware() -> None:
    clock: Clock = SystemClock()

    assert clock.now().tzinfo is UTC


def test_fixed_clock_returns_fixed_time_and_advances() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    clock = FixedClock(start)

    assert clock.now() == start
    clock.advance(timedelta(days=1))
    assert clock.now() == start + timedelta(days=1)


def test_fixed_clock_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock(datetime(2026, 1, 1))  # noqa: DTZ001 - deliberately naive


def test_sequential_ids_are_deterministic() -> None:
    gen: IdGenerator = SequentialIdGenerator("run")

    assert [gen.new_id() for _ in range(3)] == ["run-000001", "run-000002", "run-000003"]


def test_uuid_ids_are_unique() -> None:
    gen = UuidGenerator()

    assert len({gen.new_id() for _ in range(100)}) == 100
