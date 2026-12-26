"""Validated structured output: one retry, then human review (INV-07, M1-AT9).

Every structured LLM call in the agent runtime goes through `generate_validated`:
1. call the model; validate its raw JSON against the Pydantic schema;
2. if invalid, call once more, passing a summary of the validation error (locations and error
   types only, never the invalid values);
3. if still invalid, give up: `needs_human_review=True`, no value. Never coerce or guess.
Each attempt is a step: budget-checked, and traced with model, prompt version, tokens and latency.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from pydantic import BaseModel, JsonValue, ValidationError

from financial_docs_copilot.agents.budgets import BudgetGuard, BudgetLimit
from financial_docs_copilot.agents.tools.context import ToolContext
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.domain.runtime import NodeMode
from financial_docs_copilot.ports.llm import LLMProvider, PromptRef, StructuredRequest

MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class StructuredOutcome[T: BaseModel]:
    value: T | None
    attempts: int
    needs_human_review: bool = False
    budget_exceeded: BudgetLimit | None = None


def summarise_validation_error(exc: ValidationError) -> str:
    """Where and how the output was wrong, without echoing the output itself."""
    parts = [
        f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['type']}" for err in exc.errors()
    ]
    return "; ".join(parts[:20])


async def generate_validated[T: BaseModel](
    llm: LLMProvider,
    schema: type[T],
    *,
    agent: str,
    mode: NodeMode,
    prompt: PromptRef,
    inputs: dict[str, JsonValue],
    ctx: ToolContext,
    tracer: Tracer,
    guard: BudgetGuard,
    prompt_version: str | None = None,
    previous_error: str | None = None,
) -> StructuredOutcome[T]:
    """`previous_error` says a first attempt already failed elsewhere (a tool loop's final
    message), so only the retry is left (INV-07: one retry, then a human)."""
    first_attempt = 1 if previous_error is None else MAX_ATTEMPTS
    output_schema: dict[str, JsonValue] = schema.model_json_schema()
    for attempt in range(first_attempt, MAX_ATTEMPTS + 1):
        if not guard.try_step():
            return StructuredOutcome(
                value=None, attempts=attempt - 1, budget_exceeded=guard.exceeded
            )
        started = tracer.monotonic()
        try:
            async with asyncio.timeout(guard.remaining_seconds()):  # a hung call can't outlive it
                response = await llm.generate_structured(
                    StructuredRequest(
                        task=agent,
                        prompt=prompt,
                        inputs=inputs,
                        output_schema=output_schema,
                        previous_error=previous_error,
                        max_output_tokens=guard.remaining_tokens(),
                    )
                )
        except TimeoutError:
            guard.time_ran_out()
            return StructuredOutcome(value=None, attempts=attempt, budget_exceeded=guard.exceeded)
        guard.add_tokens(
            response.usage.tokens_in, response.usage.tokens_out, response.usage.cost_usd_micros
        )
        try:
            value = schema.model_validate_json(response.raw)
        except ValidationError as exc:
            previous_error = summarise_validation_error(exc)
            value = None
        await tracer.step(
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            node=agent,
            mode=mode,
            kind="llm",
            outcome="ok" if value is not None else "invalid_output",
            input_payload=inputs,
            output_payload=response.raw,
            model=response.usage.model,
            prompt_version=prompt_version or prompt.label,
            tokens_in=response.usage.tokens_in,
            tokens_out=response.usage.tokens_out,
            latency_ms=response.usage.latency_ms or tracer.elapsed_ms(started),
            item_id=guard.item_id,
        )
        if value is not None:
            return StructuredOutcome(value=value, attempts=attempt)
    return StructuredOutcome(value=None, attempts=MAX_ATTEMPTS, needs_human_review=True)
