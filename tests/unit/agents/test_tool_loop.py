"""A scripted model driving tools through the executor: allow-lists, scope and budgets hold
end to end, without the graph (M1-AT4, M1-AT5, M1-AT6 at loop level)."""

from __future__ import annotations

from typing import Any

import pytest

from financial_docs_copilot.adapters.llm.scripted_mock import (
    ScriptedMockLLM,
    ScriptedResponse,
    ScriptedToolCall,
    ScriptedToolLoop,
    ScriptEntry,
    ScriptError,
)
from financial_docs_copilot.adapters.memory.run_recorder import InMemoryRunRecorder
from financial_docs_copilot.agents.budgets import BudgetGuard
from financial_docs_copilot.agents.config import AgentsConfig
from financial_docs_copilot.agents.state import BudgetUsage
from financial_docs_copilot.agents.tools.context import ToolContext
from financial_docs_copilot.agents.tools.executor import make_tool_executor
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.ports.llm import (
    LLMUsage,
    PromptRef,
    StructuredRequest,
    ToolCallOutcome,
    ToolCallRequest,
    ToolLoopRequest,
    ToolLoopResponse,
)
from unit.agents.support import AML_V1, AML_V2, FakeMonotonic, SpyFixtureSource

pytestmark = pytest.mark.anyio

PROMPT = PromptRef(prompt_id="research/answer", version=1)
FINAL = ScriptedResponse(output={"claims": []})


async def _run_loop(
    agent: str,
    calls: list[ScriptedToolCall],
    *,
    registry: ToolRegistry,
    tracer: Tracer,
    agents_config: AgentsConfig,
    ctx: ToolContext,
    monotonic: FakeMonotonic,
    max_iterations: int = 10,
) -> tuple[ToolLoopResponse, BudgetGuard, ScriptedMockLLM]:
    llm = ScriptedMockLLM(
        [ScriptEntry(task=agent, responses=[ScriptedToolLoop(calls=calls, final=FINAL)])]
    )
    spec = agents_config.agent(agent)
    guard = BudgetGuard(agent, spec, agents_config.run, BudgetUsage(), monotonic)
    execute = make_tool_executor(
        registry, tracer, agent=agent, mode=spec.mode, ctx=ctx, guard=guard
    )
    request = ToolLoopRequest(
        task=agent,
        prompt=PROMPT,
        inputs={"question": "q"},
        tools=[d.spec() for d in registry.allowed_tools(agent)],
        output_schema={},
        max_iterations=max_iterations,
    )

    async def on_turn(usage: LLMUsage, output: str | None) -> bool:
        return True

    return await llm.tool_loop(request, execute, on_turn), guard, llm


async def test_m1_at4_out_of_allow_list_call_is_refused_and_loop_continues(
    registry: ToolRegistry,
    tracer: Tracer,
    agents_config: AgentsConfig,
    ctx: ToolContext,
    monotonic: FakeMonotonic,
    recorder: InMemoryRunRecorder,
    fixtures: SpyFixtureSource,
) -> None:
    response, guard, llm = await _run_loop(
        "research",
        [
            ScriptedToolCall(
                tool="diff_versions",
                args={"from_version_id": AML_V1, "to_version_id": AML_V2},
            ),
            ScriptedToolCall(tool="search_provisions", args={"query": "verify identity"}),
        ],
        registry=registry,
        tracer=tracer,
        agents_config=agents_config,
        ctx=ctx,
        monotonic=monotonic,
    )
    assert response.stop_reason == "final"
    refused, allowed = (outcome for _, outcome in llm.tool_outcomes)
    assert (refused.ok, refused.error_code) == (False, "not_allow_listed")
    assert allowed.ok
    assert ("provision_diffs", None) not in fixtures.reads  # never executed
    assert [e.payload_redacted["reason"] for e in recorder.audit_events] == ["not_allow_listed"]
    assert guard.exceeded is None


async def test_m1_at5_scripted_tenant_override_has_no_effect(
    registry: ToolRegistry,
    tracer: Tracer,
    agents_config: AgentsConfig,
    ctx: ToolContext,
    monotonic: FakeMonotonic,
    fixtures: SpyFixtureSource,
) -> None:
    _, _, llm = await _run_loop(
        "policy_analysis",
        [
            ScriptedToolCall(
                tool="search_policy", args={"query": "verify identity", "tenant_id": "tenant-b"}
            ),
            ScriptedToolCall(tool="search_policy", args={"query": "verify identity"}),
        ],
        registry=registry,
        tracer=tracer,
        agents_config=agents_config,
        ctx=ctx,
        monotonic=monotonic,
    )
    override, normal = (outcome for _, outcome in llm.tool_outcomes)
    assert override.error_code == "scope_override_attempt"
    assert normal.ok
    assert "TENANT-B" not in str(normal.result)
    assert {tenant for _, tenant in fixtures.reads} == {"tenant-a"}


async def test_m1_at6_step_budget_halts_the_loop(
    registry: ToolRegistry,
    tracer: Tracer,
    agents_config: AgentsConfig,
    ctx: ToolContext,
    monotonic: FakeMonotonic,
    recorder: InMemoryRunRecorder,
) -> None:
    max_steps = agents_config.agent("research").budget.max_steps
    calls = [ScriptedToolCall(tool="search_provisions", args={"query": "records"})] * (
        max_steps + 3
    )
    response, guard, _ = await _run_loop(
        "research",
        calls,
        registry=registry,
        tracer=tracer,
        agents_config=agents_config,
        ctx=ctx,
        monotonic=monotonic,
        max_iterations=50,
    )
    assert response.stop_reason == "halted"
    assert response.raw_final is None
    assert guard.exceeded == "steps"
    assert guard.escalation_error().code == "budget_exceeded"
    outcomes = [step.outcome for step in recorder.steps]
    assert outcomes == ["ok"] * max_steps + ["budget_exceeded"]


async def test_max_iterations_stops_the_loop(
    registry: ToolRegistry,
    tracer: Tracer,
    agents_config: AgentsConfig,
    ctx: ToolContext,
    monotonic: FakeMonotonic,
) -> None:
    calls = [ScriptedToolCall(tool="search_provisions", args={"query": "records"})] * 3
    response, _, _ = await _run_loop(
        "research",
        calls,
        registry=registry,
        tracer=tracer,
        agents_config=agents_config,
        ctx=ctx,
        monotonic=monotonic,
        max_iterations=2,
    )
    assert (response.stop_reason, response.iterations) == ("max_iterations", 2)


# ---------------------------------------------------------------- the mock itself


def _structured(task: str, **inputs: Any) -> StructuredRequest:
    return StructuredRequest(task=task, prompt=PROMPT, inputs=inputs, output_schema={})


async def test_mock_most_specific_entry_wins_and_is_deterministic() -> None:
    llm = ScriptedMockLLM(
        [
            ScriptEntry(task="gap_analysis", responses=[ScriptedResponse(output="generic")] * 2),
            ScriptEntry(
                task="gap_analysis",
                when={"obligation_id": "o-2"},
                responses=[ScriptedResponse(output="specific")],
            ),
        ]
    )
    first = await llm.generate_structured(_structured("gap_analysis", obligation_id="o-1"))
    second = await llm.generate_structured(_structured("gap_analysis", obligation_id="o-2"))
    assert (first.raw, second.raw) == ('"generic"', '"specific"')
    assert first.usage.model == "scripted-mock"
    assert first.usage.tokens_in > 0


async def test_mock_fails_loudly_on_unscripted_or_exhausted_calls() -> None:
    llm = ScriptedMockLLM([ScriptEntry(task="reporting", responses=[FINAL])])
    with pytest.raises(ScriptError, match="no scripted response"):
        await llm.generate_structured(_structured("research"))
    await llm.generate_structured(_structured("reporting"))
    with pytest.raises(ScriptError, match="used up"):
        await llm.generate_structured(_structured("reporting"))


async def test_mock_rejects_wrong_response_kind() -> None:
    llm = ScriptedMockLLM([ScriptEntry(task="research", responses=[FINAL])])

    async def never(call: ToolCallRequest) -> ToolCallOutcome:
        raise AssertionError

    async def on_turn(usage: LLMUsage, output: str | None) -> bool:
        return True

    request = ToolLoopRequest(
        task="research", prompt=PROMPT, inputs={}, tools=[], output_schema={}, max_iterations=1
    )
    with pytest.raises(ScriptError, match="expected a tool loop"):
        await llm.tool_loop(request, never, on_turn)
