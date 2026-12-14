"""Bridges a model's tool loop to the registry, under a budget (INV-10, M1-AT4/AT6).

The LLM adapter calls `execute(request)` for each tool call the model makes. Here we:
- stop the loop (`halt=True`) once the agent's budget is used up, recording the attempt;
- otherwise route the call through the registry, which checks the allow-list, role and scope.
A refusal is reported back to the model as an error code; the loop may continue, and repeated
refusals use up the step budget, which escalates.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from pydantic import JsonValue

from financial_docs_copilot.agents.budgets import BudgetGuard
from financial_docs_copilot.agents.tools.context import ToolContext
from financial_docs_copilot.agents.tools.definition import ToolResult
from financial_docs_copilot.agents.tools.registry import ToolInvocation, ToolRegistry
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.domain.runtime import NodeMode
from financial_docs_copilot.ports.llm import ToolCallOutcome, ToolCallRequest, ToolExecutor

ToolObserver = Callable[[str, ToolResult], None]


async def budgeted_invoke(
    registry: ToolRegistry,
    tracer: Tracer,
    *,
    agent: str,
    mode: NodeMode,
    ctx: ToolContext,
    guard: BudgetGuard,
    tool: str,
    args: Mapping[str, JsonValue],
) -> ToolInvocation | None:
    """Invoke a tool if the budget allows. `None` means the budget is used up (step recorded)."""
    if not guard.try_step():
        await tracer.step(
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            node=agent,
            mode=mode,
            kind="tool",
            outcome="budget_exceeded",
            tool_name=tool if tool in registry.tools else "unknown",
            input_payload=dict(args),
            item_id=guard.item_id,
        )
        return None
    return await registry.invoke(agent, tool, args, ctx, item_id=guard.item_id)


def make_tool_executor(
    registry: ToolRegistry,
    tracer: Tracer,
    *,
    agent: str,
    mode: NodeMode,
    ctx: ToolContext,
    guard: BudgetGuard,
    observe: ToolObserver | None = None,
) -> ToolExecutor:
    """`observe(tool, result)` sees each successful result, e.g. to collect evidence from
    tool output rather than from what the model claims (INV-04)."""

    async def execute(call: ToolCallRequest) -> ToolCallOutcome:
        invocation = await budgeted_invoke(
            registry,
            tracer,
            agent=agent,
            mode=mode,
            ctx=ctx,
            guard=guard,
            tool=call.tool,
            args=call.args,
        )
        if invocation is None:
            return ToolCallOutcome(ok=False, error_code="budget_exceeded", halt=True)
        if observe is not None and invocation.result is not None:
            observe(call.tool, invocation.result)
        return invocation.to_call_outcome()

    return execute
