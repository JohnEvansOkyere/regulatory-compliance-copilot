"""The paid trial, driven by the free stand-in: the cap holds and only safe data is sent."""

from __future__ import annotations

from typing import Any

import pytest

from financial_docs_copilot.adapters.llm.extractive import ExtractiveLLM
from financial_docs_copilot.evals.live import CappedLLM, questions, trial
from financial_docs_copilot.ports.llm import LLMUsage

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class _Priced(ExtractiveLLM):
    """The stand-in, charging one cent per call or turn."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def _charge(self, usage: LLMUsage) -> LLMUsage:
        self.calls += 1
        return usage.model_copy(update={"cost_usd_micros": 10_000})

    async def generate_structured(self, request: Any) -> Any:
        response = await super().generate_structured(request)
        return response.model_copy(update={"usage": self._charge(response.usage)})

    async def tool_loop(self, request: Any, execute: Any, on_turn: Any) -> Any:
        async def priced(usage: LLMUsage, output: str | None) -> bool:
            within: bool = await on_turn(self._charge(usage), output)
            return within

        return await super().tool_loop(request, execute, priced)


def test_only_synthetic_dev_questions_are_sent() -> None:
    plain, hostile = questions(None)
    assert plain and hostile
    assert {e.split for e in [*plain, *hostile]} == {"dev"}
    assert {e.corpus for e in [*plain, *hostile]} == {"synthetic_regulator", "synthetic_hostile"}


async def test_the_cap_stops_the_trial() -> None:
    inner = _Priced()
    llm = CappedLLM(inner, max_usd=0.10)
    _, records = await trial(llm, limit=None, concurrency=1)
    assert len(records) < sum(len(q) for q in questions(None))
    assert inner.calls == 10  # ten cents, one cent each, and nothing after that
    assert llm.spent_micros == 100_000


async def test_answers_are_recorded_with_their_quotes() -> None:
    scored, records = await trial(CappedLLM(_Priced(), max_usd=100), limit=3)
    assert len(scored) == len(records) == 3
    assert any(c["quotes"] for r in records for c in r["claims"])
