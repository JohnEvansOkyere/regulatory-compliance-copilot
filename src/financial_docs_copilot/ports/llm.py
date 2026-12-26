"""LLM port (INV-16). Every model call goes through `LLMProvider`; vendors live in adapters.

The provider returns *raw* JSON text. Validating it against a Pydantic schema, with one retry and
then `needs_human_review`, is the agent runtime's job (`agents/structured.py`, INV-07), so no
adapter can silently coerce output.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class _PortModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PromptRef(_PortModel):
    """A versioned runtime prompt, e.g. `prompt_id="gap_analysis/assess_coverage"`, version 1."""

    prompt_id: str = Field(pattern=r"^[a-z][a-z0-9_]*/[a-z][a-z0-9_]*$")
    version: int = Field(ge=1)

    @property
    def label(self) -> str:
        return f"{self.prompt_id}.v{self.version}"


class LLMUsage(_PortModel):
    model: str
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    latency_ms: int = Field(default=0, ge=0)
    cost_usd_micros: int = Field(
        default=0, ge=0, description="Estimated from list prices; 0 when unknown or free."
    )


class StructuredRequest(_PortModel):
    """Ask for one JSON object matching `output_schema`."""

    task: str = Field(description="The calling node, e.g. 'gap_analysis'. Used for routing/mocks.")
    prompt: PromptRef
    inputs: dict[str, JsonValue]
    output_schema: dict[str, JsonValue]
    previous_error: str | None = Field(
        default=None, description="Validation error summary from the previous attempt (retry)."
    )
    max_output_tokens: int | None = Field(
        default=None, ge=1, description="Budget left; the provider's own cap still applies."
    )


class StructuredResponse(_PortModel):
    raw: str
    usage: LLMUsage


class ToolSpec(_PortModel):
    """What the model is told about a tool. Never includes scope fields (INV-13)."""

    name: str
    description: str
    args_schema: dict[str, JsonValue]


class ToolCallRequest(_PortModel):
    tool: str
    args: dict[str, JsonValue]


class ToolCallOutcome(_PortModel):
    """What the runtime tells the model after a tool call.

    `halt=True` means the runtime refuses to continue the loop (e.g. budget exhausted).
    """

    ok: bool
    result: JsonValue = None
    error_code: str | None = None
    halt: bool = False


ToolExecutor = Callable[[ToolCallRequest], Awaitable[ToolCallOutcome]]
# Called after every model turn of a tool loop with that turn's usage and its text output (None
# for a turn that only asked for tools). False means the budget is used up: stop the loop.
TurnHook = Callable[[LLMUsage, str | None], Awaitable[bool]]


class ToolLoopRequest(_PortModel):
    task: str
    prompt: PromptRef
    inputs: dict[str, JsonValue]
    tools: list[ToolSpec]
    output_schema: dict[str, JsonValue]
    max_iterations: int = Field(ge=1)
    max_output_tokens: int | None = Field(default=None, ge=1, description="Budget left per turn.")


class ToolLoopResponse(_PortModel):
    raw_final: str | None
    iterations: int = Field(ge=0)
    stop_reason: Literal["final", "halted", "max_iterations"]
    usage: list[LLMUsage] = Field(default_factory=list)


class LLMProvider(Protocol):
    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse: ...

    async def tool_loop(
        self, request: ToolLoopRequest, execute: ToolExecutor, on_turn: TurnHook
    ) -> ToolLoopResponse:
        """Run a model-driven tool loop. Every tool call goes through `execute`, which the agent
        runtime supplies; the provider never calls tools directly (INV-10). `on_turn` is called
        after each model turn, before its tools run, so the budget is checked turn by turn.
        `max_iterations` counts turns that ask for tools."""
        ...
