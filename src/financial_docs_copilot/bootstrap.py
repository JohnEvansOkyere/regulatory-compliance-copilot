"""Composition root: builds the agent runtime from settings. The only place that wires
adapters into ports (ADR-000). Used by the app's lifespan and by integration tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from financial_docs_copilot.adapters.fixtures.json_fixtures import JsonFixtureSource
from financial_docs_copilot.adapters.llm.demo_script import demo_script
from financial_docs_copilot.adapters.llm.scripted_mock import ScriptedMockLLM
from financial_docs_copilot.adapters.memory.run_store import InMemoryRunStore
from financial_docs_copilot.adapters.persistence.run_store import SqlRunStore
from financial_docs_copilot.agents.checkpointing import open_checkpointer
from financial_docs_copilot.agents.config import AgentsConfig
from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.events import RunEventBus
from financial_docs_copilot.agents.graph import build_graph
from financial_docs_copilot.agents.runner import Runner
from financial_docs_copilot.agents.tools.context import ToolDeps
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.core.config import CheckpointerKind, LLMProvider, Settings
from financial_docs_copilot.core.ids import IdGenerator
from financial_docs_copilot.ports.llm import LLMProvider as LLMPort
from financial_docs_copilot.ports.run_store import RunStore


@dataclass(frozen=True)
class Runtime:
    runner: Runner
    store: RunStore


def _llm(settings: Settings) -> LLMPort:
    if settings.llm_provider is LLMProvider.MOCK:
        return ScriptedMockLLM(demo_script())
    msg = f"LLM provider {settings.llm_provider.value!r} arrives in M4; use LLM_PROVIDER=mock"
    raise NotImplementedError(msg)


@asynccontextmanager
async def open_runtime(
    settings: Settings,
    config: AgentsConfig,
    *,
    clock: Clock,
    ids: IdGenerator,
    llm: LLMPort | None = None,
) -> AsyncIterator[Runtime]:
    async with AsyncExitStack() as stack:
        url = settings.database_url.get_secret_value()
        store: RunStore
        if settings.checkpointer is CheckpointerKind.POSTGRES:
            sql_store = SqlRunStore.from_url(url)
            stack.push_async_callback(sql_store.aclose)
            store = sql_store
        else:
            store = InMemoryRunStore()
        checkpointer = await stack.enter_async_context(
            open_checkpointer(settings.checkpointer.value, url)
        )

        tracer = Tracer(store, clock, ids)
        registry = ToolRegistry(
            tool_catalog().values(),
            config,
            tracer=tracer,
            deps=ToolDeps(fixtures=JsonFixtureSource(settings.tool_fixtures_path)),
        )
        deps = AgentDeps(
            config=config,
            registry=registry,
            tracer=tracer,
            llm=llm or _llm(settings),
            clock=clock,
            segregation_of_duties=settings.segregation_of_duties,
        )
        runner = Runner(
            build_graph(deps, checkpointer),
            store,
            tracer,
            clock=clock,
            ids=ids,
            events=RunEventBus(),
            segregation_of_duties=settings.segregation_of_duties,
        )
        stack.push_async_callback(runner.aclose)
        await runner.recover()
        yield Runtime(runner=runner, store=store)
