"""The tool registry: the only way an agent can run a tool (INV-10, INV-11, INV-13).

`invoke(agent, tool, args, ctx)` does, in order:
1. refuse unknown agents/tools, tools not on the agent's allow-list, state-changing tools, and
   tools needing a higher role than the run's principal holds;
2. refuse arguments that try to set a scope field (`tenant_id`, ...): the scope always comes
   from `ctx`, and the attempt is audited as possible injection (INV-03);
3. validate the arguments against the tool's schema;
4. run the tool, retrying once with jitter if it raises a retryable `ToolError`;
5. record one `AgentStep` per call. Every refusal also writes an audit event.

A refused tool never executes. The registry never raises for these cases: it returns a
`ToolInvocation` the caller (or the model) can act on.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

import structlog
from pydantic import JsonValue, ValidationError

from financial_docs_copilot.agents.config import AgentsConfig
from financial_docs_copilot.agents.tools.context import SCOPE_FIELDS, ToolContext, ToolDeps
from financial_docs_copilot.agents.tools.definition import ToolDefinition, ToolError, ToolResult
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.runtime import NodeMode, StepOutcome
from financial_docs_copilot.ports.llm import ToolCallOutcome

log = structlog.get_logger(__name__)

RefusalReason = Literal[
    "unknown_agent",
    "unknown_tool",
    "not_allow_listed",
    "state_changing",
    "insufficient_role",
    "scope_override_attempt",
]

_REFUSAL_EVENT = "agent.tool_refused"
_MAX_ATTEMPTS = 2


async def _default_backoff(attempt: int) -> None:
    # Jitter spreads retries out; not security-sensitive, so `random` is fine.
    await asyncio.sleep(0.05 * attempt + random.uniform(0, 0.05))  # noqa: S311


@dataclass(frozen=True)
class ToolInvocation:
    outcome: StepOutcome
    step_id: str
    result: ToolResult | None = None
    error: SafeError | None = None
    refusal: RefusalReason | None = None

    @property
    def ok(self) -> bool:
        return self.outcome == "ok"

    def to_call_outcome(self) -> ToolCallOutcome:
        """What the model is told. Errors are codes only."""
        if self.result is not None:
            return ToolCallOutcome(ok=True, result=self.result.model_dump(mode="json"))
        code = self.refusal or (self.error.code if self.error else self.outcome)
        return ToolCallOutcome(ok=False, error_code=code)


class ToolRegistry:
    def __init__(
        self,
        tools: Iterable[ToolDefinition],
        config: AgentsConfig,
        *,
        tracer: Tracer,
        deps: ToolDeps,
        backoff: Callable[[int], Awaitable[None]] = _default_backoff,
    ) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        for definition in tools:
            if definition.name in self._tools:
                msg = f"tool {definition.name!r} is registered twice"
                raise ValueError(msg)
            self._tools[definition.name] = definition
        self._config = config
        self._tracer = tracer
        self._deps = deps
        self._backoff = backoff

    @property
    def tools(self) -> Mapping[str, ToolDefinition]:
        return dict(self._tools)

    def allowed_tools(self, agent: str) -> list[ToolDefinition]:
        spec = self._config.agents.get(agent)
        if spec is None:
            return []
        return [self._tools[name] for name in spec.tools if name in self._tools]

    def _mode(self, agent: str) -> NodeMode:
        spec = self._config.agents.get(agent)
        return spec.mode if spec else "deterministic"

    def _check_access(self, agent: str, tool_name: str, ctx: ToolContext) -> RefusalReason | None:
        spec = self._config.agents.get(agent)
        if spec is None:
            return "unknown_agent"
        definition = self._tools.get(tool_name)
        if definition is None:
            return "unknown_tool"
        if tool_name not in spec.tools:
            return "not_allow_listed"
        if not definition.read_only:
            return "state_changing"
        if not ctx.principal.role >= definition.min_role:
            return "insufficient_role"
        return None

    async def _refuse(
        self,
        *,
        agent: str,
        tool_name: str,
        args: Mapping[str, JsonValue],
        ctx: ToolContext,
        reason: RefusalReason,
        item_id: str | None,
    ) -> ToolInvocation:
        known_tool = tool_name if tool_name in self._tools else "unknown"
        step = await self._tracer.step(
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            node=agent,
            mode=self._mode(agent),
            kind="tool",
            outcome="refused",
            tool_name=known_tool,
            input_payload=dict(args),
            item_id=item_id,
        )
        payload: dict[str, JsonValue] = {
            "agent": agent,
            "tool": known_tool,
            "reason": reason,
            "step_id": step.step_id,
        }
        if reason == "scope_override_attempt":
            scope_fields: list[JsonValue] = [*sorted(SCOPE_FIELDS & set(args))]
            payload["scope_fields"] = scope_fields
        await self._tracer.audit(
            tenant_id=ctx.tenant_id,
            actor_type="agent",
            actor_id=agent,
            event_type=_REFUSAL_EVENT,
            entity_type="agent_run",
            entity_id=ctx.run_id,
            run_id=ctx.run_id,
            correlation_id=ctx.correlation_id,
            payload=payload,
        )
        log.warning("tool_refused", agent=agent, tool=known_tool, reason=reason, run_id=ctx.run_id)
        return ToolInvocation(outcome="refused", step_id=step.step_id, refusal=reason)

    async def invoke(
        self,
        agent: str,
        tool_name: str,
        args: Mapping[str, JsonValue],
        ctx: ToolContext,
        *,
        item_id: str | None = None,
    ) -> ToolInvocation:
        reason = self._check_access(agent, tool_name, ctx)
        if reason is None and SCOPE_FIELDS & set(args):
            reason = "scope_override_attempt"
        if reason is not None:
            return await self._refuse(
                agent=agent, tool_name=tool_name, args=args, ctx=ctx, reason=reason, item_id=item_id
            )

        definition = self._tools[tool_name]
        mode = self._mode(agent)
        started = self._tracer.monotonic()

        try:
            parsed = definition.args_model.model_validate(dict(args))
        except ValidationError:
            invalid_step = await self._tracer.step(
                run_id=ctx.run_id,
                tenant_id=ctx.tenant_id,
                node=agent,
                mode=mode,
                kind="tool",
                outcome="invalid_args",
                tool_name=tool_name,
                input_payload=dict(args),
                latency_ms=self._tracer.elapsed_ms(started),
                item_id=item_id,
            )
            invalid = SafeError(
                code="invalid_tool_args",
                message="The tool arguments did not match the tool's schema.",
                node=agent,
                item_id=item_id,
            )
            return ToolInvocation(
                outcome="invalid_args", step_id=invalid_step.step_id, error=invalid
            )

        outcome: StepOutcome = "ok"
        result: ToolResult | None = None
        error: SafeError | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                result = await definition.fn(parsed, ctx, self._deps)
            except ToolError as exc:
                if exc.retryable and attempt < _MAX_ATTEMPTS:
                    await self._backoff(attempt)
                    continue
                outcome = "error"
                error = SafeError(
                    code=exc.code,
                    message="The tool failed.",
                    node=agent,
                    item_id=item_id,
                    retryable=exc.retryable,
                )
            except Exception as exc:
                # Unexpected: log the type only. The message could contain document text.
                log.error(
                    "tool_crashed",
                    agent=agent,
                    tool=tool_name,
                    run_id=ctx.run_id,
                    error_type=type(exc).__name__,
                )
                outcome = "error"
                error = SafeError(
                    code="tool_failed", message="The tool failed.", node=agent, item_id=item_id
                )
            break

        if outcome == "ok" and not isinstance(result, definition.result_model):
            outcome, result = "error", None
            error = SafeError(
                code="tool_bad_result",
                message="The tool returned an unexpected result.",
                node=agent,
                item_id=item_id,
            )

        step = await self._tracer.step(
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            node=agent,
            mode=mode,
            kind="tool",
            outcome=outcome,
            tool_name=tool_name,
            input_payload=parsed,
            output_payload=result,
            latency_ms=self._tracer.elapsed_ms(started),
            item_id=item_id,
        )
        return ToolInvocation(outcome=outcome, step_id=step.step_id, result=result, error=error)
