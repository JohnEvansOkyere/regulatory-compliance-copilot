"""Structured output: validate, retry once, then human review (INV-07, M1-AT9)."""

from __future__ import annotations

from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict

from financial_docs_copilot.adapters.llm.scripted_mock import (
    ScriptedMockLLM,
    ScriptedResponse,
    ScriptEntry,
)
from financial_docs_copilot.adapters.memory.run_recorder import InMemoryRunRecorder
from financial_docs_copilot.agents.budgets import BudgetGuard
from financial_docs_copilot.agents.config import AgentsConfig, AgentSpec, BudgetLimits
from financial_docs_copilot.agents.state import BudgetUsage
from financial_docs_copilot.agents.structured import generate_validated
from financial_docs_copilot.agents.tools.context import ToolContext
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.ports.llm import StructuredRequest
from unit.agents.support import FakeMonotonic

pytestmark = pytest.mark.anyio

VALID = {"coverage": "partial", "rationale": "Retention period is shorter."}
INVALID = {"coverage": "SECRET-INVALID-VALUE", "rationale": "x"}


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    coverage: Literal["covered", "partial", "missing", "unclear"]
    rationale: str


async def _generate(
    responses: list[ScriptedResponse],
    *,
    agents_config: AgentsConfig,
    ctx: ToolContext,
    tracer: Tracer,
    monotonic: FakeMonotonic,
    spec: AgentSpec | None = None,
) -> tuple[object, ScriptedMockLLM, BudgetGuard]:
    llm = ScriptedMockLLM([ScriptEntry(task="gap_analysis", responses=responses)])
    spec = spec or agents_config.agent("gap_analysis")
    guard = BudgetGuard(
        "gap_analysis", spec, agents_config.run, BudgetUsage(), monotonic, item_id="obl-1"
    )
    outcome = await generate_validated(
        llm,
        Assessment,
        agent="gap_analysis",
        mode=spec.mode,
        prompt=spec.prompt_ref("gap_analysis/assess_coverage"),
        inputs={"obligation_id": "obl-1"},
        ctx=ctx,
        tracer=tracer,
        guard=guard,
    )
    return outcome, llm, guard


async def test_valid_first_time(
    agents_config: AgentsConfig,
    ctx: ToolContext,
    tracer: Tracer,
    monotonic: FakeMonotonic,
    recorder: InMemoryRunRecorder,
) -> None:
    outcome, _, _ = await _generate(
        [ScriptedResponse(output=VALID)],
        agents_config=agents_config,
        ctx=ctx,
        tracer=tracer,
        monotonic=monotonic,
    )
    assert outcome.value == Assessment(**VALID)  # type: ignore[attr-defined]
    assert outcome.attempts == 1  # type: ignore[attr-defined]
    (step,) = recorder.steps
    assert (step.kind, step.outcome, step.model) == ("llm", "ok", "scripted-mock")
    assert step.prompt_version == "gap_analysis/assess_coverage.v1"
    assert step.tokens_in > 0
    assert step.tokens_out > 0
    assert step.item_id == "obl-1"


async def test_m1_at9_invalid_then_valid_retries_once_with_error_summary(
    agents_config: AgentsConfig,
    ctx: ToolContext,
    tracer: Tracer,
    monotonic: FakeMonotonic,
    recorder: InMemoryRunRecorder,
) -> None:
    outcome, llm, _ = await _generate(
        [ScriptedResponse(output=INVALID), ScriptedResponse(output=VALID)],
        agents_config=agents_config,
        ctx=ctx,
        tracer=tracer,
        monotonic=monotonic,
    )
    assert outcome.value is not None  # type: ignore[attr-defined]
    assert outcome.attempts == 2  # type: ignore[attr-defined]
    first, retry = llm.calls
    assert isinstance(first, StructuredRequest)
    assert isinstance(retry, StructuredRequest)
    assert first.previous_error is None
    assert retry.previous_error == "coverage: literal_error"
    assert "SECRET-INVALID-VALUE" not in retry.previous_error
    assert [s.outcome for s in recorder.steps] == ["invalid_output", "ok"]


async def test_m1_at9_invalid_twice_goes_to_human_review(
    agents_config: AgentsConfig,
    ctx: ToolContext,
    tracer: Tracer,
    monotonic: FakeMonotonic,
    recorder: InMemoryRunRecorder,
) -> None:
    outcome, llm, _ = await _generate(
        [ScriptedResponse(raw="not json at all"), ScriptedResponse(output=INVALID)],
        agents_config=agents_config,
        ctx=ctx,
        tracer=tracer,
        monotonic=monotonic,
    )
    assert outcome.value is None  # type: ignore[attr-defined]
    assert outcome.needs_human_review is True  # type: ignore[attr-defined]
    assert len(llm.calls) == 2  # exactly one retry, no third attempt
    assert [s.outcome for s in recorder.steps] == ["invalid_output", "invalid_output"]
    assert "not json" not in recorder.steps[0].model_dump_json()


async def test_budget_exhausted_before_call(
    agents_config: AgentsConfig, ctx: ToolContext, tracer: Tracer, monotonic: FakeMonotonic
) -> None:
    tiny = AgentSpec(
        mode="workflow",
        budget=BudgetLimits(max_steps=1, max_tokens=3000, max_seconds=10),
        prompts=["gap_analysis/assess_coverage.v1"],
    )
    outcome, llm, guard = await _generate(
        [ScriptedResponse(output=INVALID), ScriptedResponse(output=VALID)],
        agents_config=agents_config,
        ctx=ctx,
        tracer=tracer,
        monotonic=monotonic,
        spec=tiny,
    )
    assert outcome.value is None  # type: ignore[attr-defined]
    assert outcome.budget_exceeded == "steps"  # type: ignore[attr-defined]
    assert len(llm.calls) == 1
    assert guard.exceeded == "steps"
