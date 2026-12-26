"""Deterministic, scripted LLM for tests and offline demos (INV-16).

A script is a list of entries. Each entry matches calls by `task` (the calling node) and an
optional `when` subset of the request inputs, and holds the responses to return in order. A call
nothing matches, or one that has used up its entry's responses, raises `ScriptError`, so tests
fail loudly instead of drifting.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from financial_docs_copilot.ports.llm import (
    LLMUsage,
    StructuredRequest,
    StructuredResponse,
    ToolCallOutcome,
    ToolCallRequest,
    ToolExecutor,
    ToolLoopRequest,
    ToolLoopResponse,
    TurnHook,
)

MOCK_MODEL = "scripted-mock"


class ScriptError(RuntimeError):
    """The script has no response for this call. A test-authoring error, never a runtime path."""


class _ScriptModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ScriptedResponse(_ScriptModel):
    """One model output. Give `output` (serialised to JSON) or `raw` (sent verbatim, e.g. to
    simulate invalid output)."""

    kind: Literal["structured"] = "structured"
    output: JsonValue = None
    raw: str | None = None
    echo: dict[str, str] = Field(
        default_factory=dict, description="Output field -> request input to copy into it."
    )
    tokens_out: int | None = Field(default=None, ge=0)

    def text(self, inputs: Mapping[str, JsonValue]) -> str:
        if self.raw is not None:
            return self.raw
        output = self.output
        if self.echo:
            copied = {key: inputs.get(source) for key, source in self.echo.items()}
            output = (output if isinstance(output, dict) else {}) | copied
        return json.dumps(output, sort_keys=True)


class ScriptedToolCall(_ScriptModel):
    tool: str
    args: dict[str, JsonValue] = Field(default_factory=dict)
    tokens_out: int | None = Field(default=None, ge=0)


class ScriptedToolLoop(_ScriptModel):
    """A tool loop: the tool calls the model makes, in order, then its final output."""

    kind: Literal["tool_loop"] = "tool_loop"
    calls: list[ScriptedToolCall] = Field(default_factory=list)
    final: ScriptedResponse


class ScriptEntry(_ScriptModel):
    task: str
    prompt: str | None = Field(default=None, description="Only calls using this prompt ID.")
    when: dict[str, JsonValue] = Field(default_factory=dict)
    responses: list[ScriptedResponse | ScriptedToolLoop] = Field(min_length=1)
    cycle: bool = Field(
        default=False, description="Start again from the first response when used up (demos)."
    )


def _estimate_tokens(text: str) -> int:
    return len(text) // 4 + 1


class ScriptedMockLLM:
    """Implements `ports.llm.LLMProvider` from a script. Records every request in `calls`."""

    def __init__(self, script: Sequence[ScriptEntry]) -> None:
        self._entries = list(script)
        self._cursor: dict[int, int] = {}
        self.calls: list[StructuredRequest | ToolLoopRequest] = []
        self.tool_outcomes: list[tuple[ToolCallRequest, ToolCallOutcome]] = []

    def _next(
        self, task: str, prompt: str, inputs: dict[str, JsonValue]
    ) -> ScriptedResponse | ScriptedToolLoop:
        matches = [
            (index, entry)
            for index, entry in enumerate(self._entries)
            if entry.task == task
            and entry.prompt in (None, prompt)
            and all(inputs.get(key) == value for key, value in entry.when.items())
        ]
        if not matches:
            msg = f"no scripted response for task {task!r}"
            raise ScriptError(msg)
        # The most specific match wins; ties go to the earliest entry.
        index, entry = max(
            matches, key=lambda pair: (pair[1].prompt is not None, len(pair[1].when), -pair[0])
        )
        position = self._cursor.get(index, 0)
        if position >= len(entry.responses) and entry.cycle:
            position = 0
        if position >= len(entry.responses):
            msg = f"scripted responses for task {task!r} are used up"
            raise ScriptError(msg)
        self._cursor[index] = position + 1
        return entry.responses[position]

    def _usage(self, inputs: dict[str, JsonValue], text: str, tokens_out: int | None) -> LLMUsage:
        return LLMUsage(
            model=MOCK_MODEL,
            tokens_in=_estimate_tokens(json.dumps(inputs, sort_keys=True)),
            tokens_out=tokens_out if tokens_out is not None else _estimate_tokens(text),
        )

    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
        self.calls.append(request)
        response = self._next(request.task, request.prompt.prompt_id, request.inputs)
        if not isinstance(response, ScriptedResponse):
            msg = f"task {request.task!r}: expected a structured response, script has a tool loop"
            raise ScriptError(msg)
        text = response.text(request.inputs)
        return StructuredResponse(
            raw=text, usage=self._usage(request.inputs, text, response.tokens_out)
        )

    async def tool_loop(
        self, request: ToolLoopRequest, execute: ToolExecutor, on_turn: TurnHook
    ) -> ToolLoopResponse:
        self.calls.append(request)
        loop = self._next(request.task, request.prompt.prompt_id, request.inputs)
        if not isinstance(loop, ScriptedToolLoop):
            msg = f"task {request.task!r}: expected a tool loop, script has a structured response"
            raise ScriptError(msg)

        usage: list[LLMUsage] = []
        iterations = 0
        for call in loop.calls:
            if iterations >= request.max_iterations:
                return ToolLoopResponse(
                    raw_final=None, iterations=iterations, stop_reason="max_iterations", usage=usage
                )
            iterations += 1
            call_request = ToolCallRequest(tool=call.tool, args=call.args)
            usage.append(
                self._usage(request.inputs, json.dumps(call.args, sort_keys=True), call.tokens_out)
            )
            if not await on_turn(usage[-1], None):
                return ToolLoopResponse(
                    raw_final=None, iterations=iterations, stop_reason="halted", usage=usage
                )
            outcome = await execute(call_request)
            self.tool_outcomes.append((call_request, outcome))
            if outcome.halt:
                return ToolLoopResponse(
                    raw_final=None, iterations=iterations, stop_reason="halted", usage=usage
                )

        text = loop.final.text(request.inputs)
        usage.append(self._usage(request.inputs, text, loop.final.tokens_out))
        await on_turn(usage[-1], text)
        return ToolLoopResponse(
            raw_final=text, iterations=iterations, stop_reason="final", usage=usage
        )
