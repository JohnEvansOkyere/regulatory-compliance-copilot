"""Bridges a model's tool loop to the registry, under a budget (INV-10, M1-AT4/AT6).

The LLM adapter calls `execute(request)` for each tool call the model makes. Here we:
- stop the loop (`halt=True`) once the agent's budget is used up, recording the attempt;
- otherwise route the call through the registry, which checks the allow-list, role and scope.
A refusal is reported back to the model as an error code; the loop may continue, and repeated
refusals use up the step budget, which escalates.
"""

from __future__ import annotations

from financial_docs_copilot.agents.budgets import BudgetGuard
from financial_docs_copilot.agents.tools.context import ToolContext
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.domain.runtime import NodeMode
from financial_docs_copilot.ports.llm import ToolCallOutcome, ToolCallRequest, ToolExecutor


def make_tool_executor(
    registry: ToolRegistry,
    tracer: Tracer,
    *,
    agent: str,
    mode: NodeMode,
    ctx: ToolContext,
    guard: BudgetGuard,
) -> ToolExecutor:
    async def execute(call: ToolCallRequest) -> ToolCallOutcome:
        if not guard.try_step():
            await tracer.step(
                run_id=ctx.run_id,
                tenant_id=ctx.tenant_id,
                node=agent,
                mode=mode,
                kind="tool",
                outcome="budget_exceeded",
                tool_name=call.tool if call.tool in registry.tools else "unknown",
                input_payload=dict(call.args),
                item_id=guard.item_id,
            )
            return ToolCallOutcome(ok=False, error_code="budget_exceeded", halt=True)
        invocation = await registry.invoke(agent, call.tool, call.args, ctx, item_id=guard.item_id)
        return invocation.to_call_outcome()

    return execute
