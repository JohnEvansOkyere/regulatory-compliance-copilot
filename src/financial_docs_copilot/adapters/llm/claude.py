"""Claude through the Anthropic SDK (`LLM_PROVIDER=anthropic`; INV-16).

* Prompts are rendered from the versioned files; provider details stay in this module.
* Structured output uses `output_config.format`. The API accepts only part of JSON Schema, so
  the schema is simplified on the way out; the runtime still validates every answer against the
  full Pydantic model (INV-07). Output counts only if the model finished normally: a refusal, a
  cut-off or a schema failure returns empty text, which fails validation, gets the one retry and
  then goes to a human.
* The model's thinking is sent back unchanged between turns, because the API needs it there. It
  is never logged, returned or stored (INV-15).
* Prices are the list prices on the date below, used for cost *estimates* only.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any

import anthropic
from pydantic import JsonValue

from financial_docs_copilot.ports.llm import (
    LLMUsage,
    StructuredRequest,
    StructuredResponse,
    ToolCallRequest,
    ToolExecutor,
    ToolLoopRequest,
    ToolLoopResponse,
    TurnHook,
)
from financial_docs_copilot.services.prompts import PromptLibrary

DEFAULT_MODEL = "claude-sonnet-5-6"
MAX_OUTPUT_TOKENS = 8192  # includes thinking
TIMEOUT_SECONDS = 90.0
# US dollars per million tokens (input, output); platform.claude.com, checked 2026-12-22.
# A model that isn't listed is reported with cost 0 ("unknown"), never with a guess.
PRICES: Mapping[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-opus-5-6": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
}
# Sorting and rewriting a question needs little reasoning.
LOW_EFFORT_AREA = "supervisor/"


def output_schema(schema: Mapping[str, JsonValue]) -> dict[str, Any]:
    """The schema as the API accepts it. Every property is required: a model may skip an
    optional one even when it has a value for it."""
    simplified: dict[str, Any] = anthropic.transform_schema(dict(schema))

    def require_all(node: object) -> None:
        if isinstance(node, dict):
            properties = node.get("properties")
            if isinstance(properties, dict):
                node["required"] = list(properties)
            for value in node.values():
                require_all(value)
        elif isinstance(node, list):
            for value in node:
                require_all(value)

    require_all(simplified)
    return simplified


def cost_usd_micros(model: str, tokens_in: int, tokens_out: int) -> int:
    price = PRICES.get(model)
    # Dollars per million tokens are the same number as millionths of a dollar per token.
    return 0 if price is None else round(tokens_in * price[0] + tokens_out * price[1])


class ClaudeLLM:
    def __init__(self, client: Any, model: str, prompts: PromptLibrary) -> None:
        self._client = client
        self._model = model
        self._prompts = prompts

    @classmethod
    def connect(cls, api_key: str, model: str, prompts: PromptLibrary) -> ClaudeLLM:
        # Without a key the SDK looks for its own sign-in (environment or `ant auth login`).
        client = anthropic.AsyncAnthropic(
            api_key=api_key or None, timeout=TIMEOUT_SECONDS, max_retries=2
        )
        return cls(client, model or DEFAULT_MODEL, prompts)

    async def aclose(self) -> None:
        await self._client.close()

    # ------------------------------------------------------------ one API call

    async def _create(self, budget: int | None, **kwargs: Any) -> tuple[Any, LLMUsage]:
        started = time.perf_counter()
        response = await self._client.messages.create(
            model=self._model,
            max_tokens=min(MAX_OUTPUT_TOKENS, budget or MAX_OUTPUT_TOKENS),
            **kwargs,
        )
        used = response.usage
        tokens_in = (
            used.input_tokens
            + (used.cache_creation_input_tokens or 0)
            + (used.cache_read_input_tokens or 0)
        )
        usage = LLMUsage(
            model=self._model,
            tokens_in=tokens_in,
            tokens_out=used.output_tokens,
            latency_ms=round((time.perf_counter() - started) * 1000),
            cost_usd_micros=cost_usd_micros(self._model, tokens_in, used.output_tokens),
        )
        return response, usage

    @staticmethod
    def _text(response: Any) -> str:
        """The final JSON text, or "" when the model didn't finish normally."""
        if response.stop_reason != "end_turn":
            return ""
        texts = [block.text for block in response.content if block.type == "text"]
        return str(texts[-1]) if texts else ""

    def _output_config(self, prompt_id: str, schema: Mapping[str, JsonValue]) -> dict[str, Any]:
        config: dict[str, Any] = {
            "format": {"type": "json_schema", "schema": output_schema(schema)}
        }
        if prompt_id.startswith(LOW_EFFORT_AREA):
            config["effort"] = "low"
        return config

    # ------------------------------------------------------------ the port

    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
        prompt = self._prompts.get(request.prompt).render(request.inputs)
        user = prompt.user
        if request.previous_error is not None:
            user += (
                "\n\nA previous answer did not match the required format "
                f"({request.previous_error}). Return a corrected answer."
            )
        response, usage = await self._create(
            request.max_output_tokens,
            system=prompt.system,
            messages=[{"role": "user", "content": user}],
            output_config=self._output_config(request.prompt.prompt_id, request.output_schema),
        )
        return StructuredResponse(raw=self._text(response), usage=usage)

    async def tool_loop(
        self, request: ToolLoopRequest, execute: ToolExecutor, on_turn: TurnHook
    ) -> ToolLoopResponse:
        prompt = self._prompts.get(request.prompt).render(request.inputs)
        tools = [
            {"name": t.name, "description": t.description, "input_schema": t.args_schema}
            for t in request.tools
        ]
        output_config = self._output_config(request.prompt.prompt_id, request.output_schema)
        # Only ever appended to: the API checks that earlier messages come back unchanged.
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt.user}]
        usage: list[LLMUsage] = []
        iterations = 0
        while True:
            last = iterations >= request.max_iterations  # no tools left: ask for the grade
            response, used = await self._create(
                request.max_output_tokens,
                system=prompt.system,
                messages=messages,
                tools=tools,
                tool_choice={"type": "none" if last else "auto"},
                output_config=output_config,
            )
            usage.append(used)
            calls = (
                [b for b in response.content if b.type == "tool_use"]
                if response.stop_reason == "tool_use" and not last
                else []
            )
            final = None if calls else self._text(response)
            within_budget = await on_turn(used, final)
            if not calls:
                return ToolLoopResponse(
                    raw_final=final, iterations=iterations, stop_reason="final", usage=usage
                )
            halted = ToolLoopResponse(
                raw_final=None, iterations=iterations, stop_reason="halted", usage=usage
            )
            if not within_budget:
                return halted
            iterations += 1
            results: list[dict[str, Any]] = []
            for call in calls:
                outcome = await execute(ToolCallRequest(tool=call.name, args=dict(call.input)))
                if outcome.halt:
                    return halted.model_copy(update={"iterations": iterations})
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "content": json.dumps(outcome.result)
                        if outcome.ok
                        else f"error: {outcome.error_code}",
                        "is_error": not outcome.ok,
                    }
                )
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": results})
