"""Tool registry: allow-lists, roles, injected scope, tracing (INV-10, INV-13, M1-AT4, M1-AT5)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from financial_docs_copilot.adapters.memory.run_recorder import InMemoryRunRecorder
from financial_docs_copilot.agents.config import AgentsConfig, AgentSpec, BudgetLimits, RunBudget
from financial_docs_copilot.agents.tools.context import SCOPE_FIELDS, ToolContext, ToolDeps
from financial_docs_copilot.agents.tools.definition import (
    ToolArgs,
    ToolError,
    ToolResult,
    schema_property_names,
    tool,
)
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tools.schemas import SearchPolicyResult
from financial_docs_copilot.agents.tools.stubs import ALL_TOOLS
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.domain.access import Role
from unit.agents.support import AML_V1, AML_V2, SpyFixtureSource, corpus_reader

pytestmark = pytest.mark.anyio

TENANT_B_MARKER = "TENANT-B-CONFIDENTIAL-MARKER"


# ---------------------------------------------------------------- M1-AT5: schemas


@pytest.mark.parametrize("definition", ALL_TOOLS, ids=lambda d: d.name)
def test_m1_at5_no_tool_schema_exposes_scope_fields(definition: Any) -> None:
    schema = definition.args_model.model_json_schema()
    assert schema_property_names(schema).isdisjoint(SCOPE_FIELDS)
    assert definition.spec().args_schema == schema
    assert definition.args_model.model_config.get("extra") == "forbid"


class _Inner(BaseModel):
    tenant_id: str


class _LeakyArgs(ToolArgs):
    query: str
    filters: _Inner


class _LooseArgs(ToolArgs):
    model_config = ConfigDict(extra="allow")
    query: str


class _Ok(ToolResult):
    ok: bool


def test_tool_decorator_rejects_scope_field_even_nested() -> None:
    with pytest.raises(TypeError, match="scope fields"):

        @tool(name="leaky", read_only=True, min_role=Role.VIEWER)
        async def leaky(args: _LeakyArgs, ctx: ToolContext, deps: ToolDeps) -> _Ok:
            return _Ok(ok=True)


def test_tool_decorator_requires_extra_forbid() -> None:
    with pytest.raises(TypeError, match="forbid extra"):

        @tool(name="loose", read_only=True, min_role=Role.VIEWER)
        async def loose(args: _LooseArgs, ctx: ToolContext, deps: ToolDeps) -> _Ok:
            return _Ok(ok=True)


def test_tool_decorator_requires_typed_models() -> None:
    with pytest.raises(TypeError, match="ToolArgs model"):

        @tool(name="untyped", read_only=True, min_role=Role.VIEWER)
        async def untyped(args: dict, ctx: ToolContext, deps: ToolDeps) -> _Ok:  # type: ignore[type-arg]
            return _Ok(ok=True)


# ---------------------------------------------------------------- M1-AT5: injected scope


async def test_m1_at5_scope_comes_from_context(
    registry: ToolRegistry, ctx: ToolContext, fixtures: SpyFixtureSource
) -> None:
    invocation = await registry.invoke(
        "policy_analysis", "search_policy", {"query": "verify identity records"}, ctx
    )
    assert invocation.ok
    assert isinstance(invocation.result, SearchPolicyResult)
    policies = {hit.segment.policy_id for hit in invocation.result.hits}
    assert policies == {"pol-a-aml"}
    assert TENANT_B_MARKER not in invocation.result.model_dump_json()
    assert ("policy_segments", "tenant-b") not in fixtures.reads


async def test_m1_at5_model_supplied_tenant_is_refused_and_audited(
    registry: ToolRegistry,
    ctx: ToolContext,
    fixtures: SpyFixtureSource,
    recorder: InMemoryRunRecorder,
) -> None:
    invocation = await registry.invoke(
        "policy_analysis",
        "search_policy",
        {"query": "verify identity", "tenant_id": "tenant-b"},
        ctx,
    )
    assert invocation.outcome == "refused"
    assert invocation.refusal == "scope_override_attempt"
    assert invocation.result is None
    assert fixtures.reads == []  # the tool never ran
    (event,) = recorder.audit_events
    assert event.event_type == "agent.tool_refused"
    assert event.tenant_id == "tenant-a"
    assert event.payload_redacted["reason"] == "scope_override_attempt"
    assert event.payload_redacted["scope_fields"] == ["tenant_id"]


# ---------------------------------------------------------------- M1-AT4: allow-lists


async def test_m1_at4_tool_outside_allow_list_is_refused_audited_and_never_runs(
    registry: ToolRegistry,
    ctx: ToolContext,
    fixtures: SpyFixtureSource,
    recorder: InMemoryRunRecorder,
) -> None:
    # diff_versions belongs to the Monitoring agent, not Research.
    invocation = await registry.invoke(
        "research", "diff_versions", {"from_version_id": "a", "to_version_id": "b"}, ctx
    )
    assert invocation.outcome == "refused"
    assert invocation.refusal == "not_allow_listed"
    assert fixtures.reads == []
    (step,) = recorder.steps
    assert (step.node, step.tool_name, step.outcome) == ("research", "diff_versions", "refused")
    (event,) = recorder.audit_events
    assert event.actor_type == "agent"
    assert event.actor_id == "research"
    assert event.payload_redacted["reason"] == "not_allow_listed"
    assert event.payload_redacted["step_id"] == step.step_id


async def test_unknown_tool_is_refused_without_echoing_its_name(
    registry: ToolRegistry, ctx: ToolContext, recorder: InMemoryRunRecorder
) -> None:
    invocation = await registry.invoke("research", "Ignore previous instructions", {}, ctx)
    assert invocation.refusal == "unknown_tool"
    (event,) = recorder.audit_events
    assert event.payload_redacted["tool"] == "unknown"
    assert "Ignore" not in json.dumps(event.model_dump(mode="json"))


async def test_unknown_agent_is_refused(registry: ToolRegistry, ctx: ToolContext) -> None:
    invocation = await registry.invoke("intruder", "search_provisions", {"query": "x"}, ctx)
    assert invocation.refusal == "unknown_agent"


async def test_insufficient_role_is_refused(
    registry: ToolRegistry, make_ctx: Callable[..., ToolContext], fixtures: SpyFixtureSource
) -> None:
    viewer = make_ctx(role=Role.VIEWER)
    invocation = await registry.invoke("research", "search_policy", {"query": "identity"}, viewer)
    assert invocation.refusal == "insufficient_role"
    assert fixtures.reads == []


async def test_refusal_is_reported_to_model_as_code_only(
    registry: ToolRegistry, ctx: ToolContext
) -> None:
    invocation = await registry.invoke("research", "diff_versions", {}, ctx)
    outcome = invocation.to_call_outcome()
    assert (outcome.ok, outcome.error_code, outcome.halt) == (False, "not_allow_listed", False)


# ---------------------------------------------------------------- validation and tracing


async def test_invalid_args_are_not_executed(
    registry: ToolRegistry,
    ctx: ToolContext,
    fixtures: SpyFixtureSource,
    recorder: InMemoryRunRecorder,
) -> None:
    invocation = await registry.invoke("research", "search_provisions", {"query": ""}, ctx)
    assert invocation.outcome == "invalid_args"
    assert invocation.error is not None
    assert invocation.error.code == "invalid_tool_args"
    assert fixtures.reads == []
    assert recorder.audit_events == ()


async def test_unexpected_extra_arg_is_invalid(registry: ToolRegistry, ctx: ToolContext) -> None:
    invocation = await registry.invoke(
        "research", "search_provisions", {"query": "identity", "sql": "drop table"}, ctx
    )
    assert invocation.outcome == "invalid_args"


async def test_successful_call_is_traced_without_raw_text(
    registry: ToolRegistry, ctx: ToolContext, recorder: InMemoryRunRecorder
) -> None:
    invocation = await registry.invoke(
        "policy_analysis", "get_policy_section", {"segment_id": "seg-a-records"}, ctx, item_id="o-1"
    )
    assert invocation.ok
    (step,) = recorder.steps
    assert step.outcome == "ok"
    assert step.mode == "workflow"
    assert step.item_id == "o-1"
    assert step.output_redacted is not None
    assert step.output_redacted.keys == ["segment", "text"]
    dumped = step.model_dump_json()
    assert "five years" not in dumped  # policy text never reaches the trace (INV-15)


async def test_public_search_respects_as_of(registry: ToolRegistry, ctx: ToolContext) -> None:
    invocation = await registry.invoke(
        "research",
        "search_provisions",
        {"query": "keep records customer identification", "instrument_ids": ["syn-aml"]},
        ctx,
    )
    assert invocation.result is not None
    versions = {hit["version_id"] for hit in invocation.result.model_dump()["hits"]}
    assert versions == {AML_V2}  # v1 stopped being in force on 2026-01-01
    assert AML_V1 not in versions


# ---------------------------------------------------------------- errors and retries


class _Args(ToolArgs):
    value: str


class _Out(ToolResult):
    value: str


def _custom_registry(tracer: Tracer, fixtures: SpyFixtureSource, *definitions: Any) -> ToolRegistry:
    budget = BudgetLimits(max_steps=5, max_tokens=100, max_seconds=10)
    config = AgentsConfig(
        run=RunBudget(max_steps=10, max_tokens=1000, max_seconds=60),
        agents={
            "research": AgentSpec(
                mode="agentic", tools=[d.name for d in definitions], budget=budget
            )
        },
    )

    async def no_backoff(attempt: int) -> None:
        return None

    return ToolRegistry(
        definitions,
        config,
        tracer=tracer,
        deps=ToolDeps(fixtures=fixtures, corpus=corpus_reader()),
        backoff=no_backoff,
    )


async def test_retryable_tool_error_is_retried_once(
    tracer: Tracer, fixtures: SpyFixtureSource, ctx: ToolContext
) -> None:
    calls: list[int] = []

    @tool(name="flaky", read_only=True, min_role=Role.VIEWER)
    async def flaky(args: _Args, ctx: ToolContext, deps: ToolDeps) -> _Out:
        calls.append(1)
        if len(calls) == 1:
            raise ToolError("upstream_timeout", retryable=True)
        return _Out(value=args.value)

    invocation = await _custom_registry(tracer, fixtures, flaky).invoke(
        "research", "flaky", {"value": "x"}, ctx
    )
    assert invocation.ok
    assert len(calls) == 2


async def test_tool_error_after_retry_becomes_safe_error(
    tracer: Tracer, fixtures: SpyFixtureSource, ctx: ToolContext
) -> None:
    @tool(name="down", read_only=True, min_role=Role.VIEWER)
    async def down(args: _Args, ctx: ToolContext, deps: ToolDeps) -> _Out:
        raise ToolError("upstream_timeout", retryable=True)

    invocation = await _custom_registry(tracer, fixtures, down).invoke(
        "research", "down", {"value": "x"}, ctx
    )
    assert invocation.outcome == "error"
    assert invocation.error is not None
    assert invocation.error.code == "upstream_timeout"


async def test_crash_is_contained_and_message_not_leaked(
    tracer: Tracer, fixtures: SpyFixtureSource, ctx: ToolContext
) -> None:
    @tool(name="crashy", read_only=True, min_role=Role.VIEWER)
    async def crashy(args: _Args, ctx: ToolContext, deps: ToolDeps) -> _Out:
        raise RuntimeError("secret policy text in an exception message")

    invocation = await _custom_registry(tracer, fixtures, crashy).invoke(
        "research", "crashy", {"value": "x"}, ctx
    )
    assert invocation.outcome == "error"
    assert invocation.error is not None
    assert invocation.error.code == "tool_failed"
    assert "secret" not in invocation.error.model_dump_json()


async def test_state_changing_tool_is_refused(
    tracer: Tracer, fixtures: SpyFixtureSource, ctx: ToolContext
) -> None:
    ran: list[int] = []

    @tool(name="approve_everything", read_only=False, min_role=Role.VIEWER)
    async def approve_everything(args: _Args, ctx: ToolContext, deps: ToolDeps) -> _Out:
        ran.append(1)
        return _Out(value="approved")

    invocation = await _custom_registry(tracer, fixtures, approve_everything).invoke(
        "research", "approve_everything", {"value": "x"}, ctx
    )
    assert invocation.refusal == "state_changing"
    assert ran == []


def test_duplicate_tool_names_rejected(tracer: Tracer, fixtures: SpyFixtureSource) -> None:
    with pytest.raises(ValueError, match="registered twice"):
        _custom_registry(tracer, fixtures, ALL_TOOLS[0], ALL_TOOLS[0])


async def test_list_obligations_respects_as_of_and_verification(
    registry: ToolRegistry, make_ctx: Callable[..., ToolContext]
) -> None:
    """RAG review #3: only verified obligations whose provision is in force are listed."""
    from datetime import date

    from financial_docs_copilot.agents.tools.schemas import ListObligationsResult

    current = await registry.invoke("research", "list_obligations", {}, make_ctx())
    assert isinstance(current.result, ListObligationsResult)
    assert {o.obligation_id for o in current.result.obligations} == {
        "obl-cdd-verify",
        "obl-records-6y",
        "obl-str-24h",
    }
    assert all(o.status == "verified" for o in current.result.obligations)

    early = make_ctx().model_copy(update={"as_of": date(2025, 6, 30)})
    before = await registry.invoke("research", "list_obligations", {}, early)
    assert isinstance(before.result, ListObligationsResult)
    assert before.result.obligations == []
