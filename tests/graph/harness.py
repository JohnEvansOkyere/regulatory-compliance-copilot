"""Builds and drives the real compiled graph with the scripted mock LLM, fixture tools and an
in-memory checkpointer. No network, no database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from financial_docs_copilot.adapters.llm.scripted_mock import ScriptedMockLLM, ScriptEntry
from financial_docs_copilot.adapters.memory.run_recorder import InMemoryRunRecorder
from financial_docs_copilot.agents.checkpointing import checkpoint_serializer
from financial_docs_copilot.agents.config import AgentsConfig, load_agents_config
from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.graph import CompiledGraph, build_graph
from financial_docs_copilot.agents.hitl import approval_id_for
from financial_docs_copilot.agents.state import CaseState, TaskRequest
from financial_docs_copilot.agents.tools.context import ToolDeps
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.core.clock import FixedClock
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.domain.approvals import InterruptKind
from financial_docs_copilot.services.prompts import PromptLibrary
from graph.scripts import INTENT
from unit.agents.support import (
    AGENTS_YAML,
    AS_OF,
    REPO_ROOT,
    FakeMonotonic,
    SpyFixtureSource,
    corpus_reader,
    placeholder_fixtures,
)

ANALYST = Principal(tenant_id="tenant-a", user_id="tenant-a-analyst", role=Role.ANALYST)
OFFICER = Principal(
    tenant_id="tenant-a", user_id="tenant-a-compliance_officer", role=Role.COMPLIANCE_OFFICER
)
RUN_UUID = UUID(int=42)
INTERRUPTED = "__interrupt__"


def load_config() -> AgentsConfig:
    return load_agents_config(
        AGENTS_YAML, tools=tool_catalog(), run_max_tokens=200_000, run_max_seconds=900
    )


async def _no_backoff(attempt: int) -> None:
    return None


@dataclass
class Harness:
    graph: CompiledGraph
    llm: Any
    recorder: InMemoryRunRecorder
    fixtures: SpyFixtureSource
    thread: dict[str, Any]

    async def start(self, state: CaseState) -> list[str]:
        return await self._drive(state)

    async def resume(self, decision: dict[str, Any]) -> list[str]:
        return await self._drive(Command(resume=decision))

    async def _drive(self, value: Any) -> list[str]:
        trajectory: list[str] = []
        async for update in self.graph.astream(value, self.thread, stream_mode="updates"):
            trajectory.extend(update.keys())
        return trajectory

    async def state(self) -> CaseState:
        snapshot = await self.graph.aget_state(self.thread)
        return CaseState.model_validate(snapshot.values)

    async def pending(self) -> list[dict[str, Any]]:
        snapshot = await self.graph.aget_state(self.thread)
        return [dict(i.value) for i in snapshot.interrupts]

    async def next_nodes(self) -> tuple[str, ...]:
        return tuple((await self.graph.aget_state(self.thread)).next)


def make_harness(
    script: list[ScriptEntry],
    *,
    config: AgentsConfig | None = None,
    segregation_of_duties: bool = True,
    llm: Any = None,
) -> Harness:
    config = config or load_config()
    recorder = InMemoryRunRecorder()
    monotonic = FakeMonotonic()
    clock = FixedClock(datetime(2026, 6, 30, 9, 0, tzinfo=UTC))
    tracer = Tracer(recorder, clock, SequentialIdGenerator("rec"), monotonic=monotonic)
    fixtures = SpyFixtureSource(placeholder_fixtures())
    corpus = corpus_reader()
    registry = ToolRegistry(
        tool_catalog().values(),
        config,
        tracer=tracer,
        deps=ToolDeps(fixtures=fixtures, corpus=corpus),
        backoff=_no_backoff,
    )
    # Most tests aren't about the supervisor's questions to the model: answer those by default.
    if not any(entry.task == "supervisor" for entry in script):
        script = [*script, INTENT]
    llm = llm or ScriptedMockLLM(script)
    deps = AgentDeps(
        config=config,
        registry=registry,
        tracer=tracer,
        llm=llm,
        clock=clock,
        corpus=corpus,
        segregation_of_duties=segregation_of_duties,
        prompts=PromptLibrary.load(REPO_ROOT / "prompts"),
    )
    graph = build_graph(deps, checkpointer=InMemorySaver(serde=checkpoint_serializer()))
    return Harness(
        graph=graph,
        llm=llm,
        recorder=recorder,
        fixtures=fixtures,
        thread={"configurable": {"thread_id": str(RUN_UUID)}},
    )


def initial_state(
    request: TaskRequest | dict[str, Any], principal: Principal = ANALYST, **extra: Any
) -> CaseState:
    kind = request["kind"] if isinstance(request, dict) else request.kind
    extra.setdefault("as_of", AS_OF)
    return CaseState(
        run_id=RUN_UUID,
        tenant_id=principal.tenant_id,
        principal=principal,
        task_type=kind,
        request=request,
        **extra,
    )


def decision(
    kind: InterruptKind,
    verdict: str = "approve",
    approver: Principal = OFFICER,
    reason: str | None = None,
    edits: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "approval_id": approval_id_for(RUN_UUID, kind),
        "decision": verdict,
        "approver": approver.model_dump(mode="json"),
        "reason": reason,
        "edits": edits or [],
    }
