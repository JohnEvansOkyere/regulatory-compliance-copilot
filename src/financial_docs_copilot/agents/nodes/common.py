"""Shared machinery for nodes: a per-invocation kit and a containment wrapper.

`NodeKit` bundles one node invocation's agent spec, tool context and budget guard, and gives
budgeted tool calls, validated LLM calls and traced tool loops. `contained(...)` wraps every node
so that:
- an unexpected exception becomes `status="failed"` with a `SafeError` (type logged, message not);
- a node can never update an immutable field (tenant, principal, request, ...): that's a bug and
  raises (INV-03, INV-13);
- LangGraph's own control-flow exceptions (interrupts) pass through untouched.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog
from langgraph.errors import GraphBubbleUp
from pydantic import BaseModel, JsonValue

from financial_docs_copilot.agents.budgets import BudgetGuard
from financial_docs_copilot.agents.config import AgentSpec
from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.state import IMMUTABLE_FIELDS, BudgetUsage, CaseState
from financial_docs_copilot.agents.structured import StructuredOutcome, generate_validated
from financial_docs_copilot.agents.tools.context import ToolContext
from financial_docs_copilot.agents.tools.definition import ToolResult
from financial_docs_copilot.agents.tools.executor import (
    ToolObserver,
    budgeted_invoke,
    make_tool_executor,
)
from financial_docs_copilot.agents.tools.registry import ToolInvocation
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.ports.llm import LLMUsage, PromptRef, ToolLoopRequest, ToolLoopResponse

log = structlog.get_logger(__name__)

TERMINAL_STATUSES = frozenset({"completed", "abstained", "escalated", "failed"})

Update = dict[str, Any]


@dataclass
class NodeKit:
    deps: AgentDeps
    agent: str
    spec: AgentSpec
    ctx: ToolContext
    guard: BudgetGuard
    errors: list[SafeError] = field(default_factory=list)

    @classmethod
    def start(
        cls,
        deps: AgentDeps,
        agent: str,
        ctx: ToolContext,
        used: BudgetUsage,
        *,
        item_id: str | None = None,
    ) -> NodeKit:
        spec = deps.config.agent(agent)
        guard = BudgetGuard(
            agent, spec, deps.config.run, used, deps.tracer.monotonic, item_id=item_id
        )
        return cls(deps=deps, agent=agent, spec=spec, ctx=ctx, guard=guard)

    @classmethod
    def for_state(cls, deps: AgentDeps, agent: str, state: CaseState) -> NodeKit:
        return cls.start(deps, agent, ToolContext.from_state(state), state.budget)

    def out_of_budget(self) -> bool:
        """A method, not a property, so type checkers re-read it after every await."""
        return self.guard.exceeded is not None

    async def tool[R: ToolResult](
        self, name: str, args: Mapping[str, JsonValue], result_type: type[R]
    ) -> R | None:
        """Call an allow-listed tool. `None` if refused, failed, or out of budget (recorded)."""
        invocation: ToolInvocation | None = await budgeted_invoke(
            self.deps.registry,
            self.deps.tracer,
            agent=self.agent,
            mode=self.spec.mode,
            ctx=self.ctx,
            guard=self.guard,
            tool=name,
            args=args,
        )
        if invocation is None:
            return None
        if invocation.error is not None:
            self.errors.append(invocation.error)
        if isinstance(invocation.result, result_type):
            return invocation.result
        return None

    def _recorded(self, prompt: PromptRef) -> str:
        prompts = self.deps.prompts
        return prompt.label if prompts is None else prompts.recorded_version(prompt)

    async def structured[T: BaseModel](
        self,
        schema: type[T],
        prompt_id: str,
        inputs: dict[str, JsonValue],
        *,
        previous_error: str | None = None,
    ) -> StructuredOutcome[T]:
        prompt = self.spec.prompt_ref(prompt_id)
        return await generate_validated(
            self.deps.llm,
            schema,
            agent=self.agent,
            mode=self.spec.mode,
            prompt=prompt,
            prompt_version=self._recorded(prompt),
            previous_error=previous_error,
            inputs=inputs,
            ctx=self.ctx,
            tracer=self.deps.tracer,
            guard=self.guard,
        )

    async def tool_loop(
        self,
        prompt_id: str,
        inputs: dict[str, JsonValue],
        output_schema: type[BaseModel],
        *,
        max_iterations: int,
        observe: ToolObserver | None = None,
    ) -> ToolLoopResponse:
        """Every model turn is a step: charged against the budget and traced as it happens, so
        a runaway loop stops at the turn that crosses a limit."""
        prompt = self.spec.prompt_ref(prompt_id)
        execute = make_tool_executor(
            self.deps.registry,
            self.deps.tracer,
            agent=self.agent,
            mode=self.spec.mode,
            ctx=self.ctx,
            guard=self.guard,
            observe=observe,
        )
        turn_started = self.deps.tracer.monotonic()

        async def on_turn(usage: LLMUsage, output: str | None) -> bool:
            nonlocal turn_started
            within = self.guard.try_step()
            self.guard.add_tokens(usage.tokens_in, usage.tokens_out, usage.cost_usd_micros)
            within = within and self.guard.exceeded is None
            await self.deps.tracer.step(
                run_id=self.ctx.run_id,
                tenant_id=self.ctx.tenant_id,
                node=self.agent,
                mode=self.spec.mode,
                kind="llm",
                outcome="ok" if within else "budget_exceeded",
                input_payload=inputs,
                output_payload=output,
                model=usage.model,
                prompt_version=self._recorded(prompt),
                tokens_in=usage.tokens_in,
                tokens_out=usage.tokens_out,
                latency_ms=usage.latency_ms or self.deps.tracer.elapsed_ms(turn_started),
                item_id=self.guard.item_id,
            )
            turn_started = self.deps.tracer.monotonic()
            return within

        request = ToolLoopRequest(
            task=self.agent,
            prompt=prompt,
            inputs=inputs,
            tools=[d.spec() for d in self.deps.registry.allowed_tools(self.agent)],
            output_schema=output_schema.model_json_schema(),
            max_iterations=max_iterations,
            max_output_tokens=self.guard.remaining_tokens(),
        )
        try:
            async with asyncio.timeout(self.guard.remaining_seconds()):
                return await self.deps.llm.tool_loop(request, execute, on_turn)
        except TimeoutError:
            self.guard.time_ran_out()
            return ToolLoopResponse(raw_final=None, iterations=0, stop_reason="halted")

    def finish(self, **fields: Any) -> Update:
        """The node's update: its fields plus this invocation's usage delta and errors."""
        errors = list(self.errors)
        if self.out_of_budget():
            errors.append(self.guard.escalation_error())
        update: Update = {"budget": self.guard.delta(), **fields}
        if errors:
            update["errors"] = errors
        return update


class NodeCallable[S: BaseModel](Protocol):
    """A graph node: takes its input model, returns a state update."""

    def __call__(self, state: S) -> Awaitable[Update]: ...


def contained[S: BaseModel](
    name: str, fn: Callable[[S, AgentDeps], Awaitable[Update]], deps: AgentDeps
) -> NodeCallable[S]:
    async def node(state: S) -> Update:
        try:
            update = await fn(state, deps)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            log.error("node_failed", node=name, error_type=type(exc).__name__)
            return {
                "status": "failed",
                "errors": [
                    SafeError(code="node_failed", message="A step of the run failed.", node=name)
                ],
            }
        forbidden = IMMUTABLE_FIELDS & update.keys()
        if forbidden:
            msg = f"node {name!r} tried to update immutable fields {sorted(forbidden)}"
            raise RuntimeError(msg)
        return update

    node.__name__ = name
    return node
