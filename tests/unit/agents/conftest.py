"""Shared setup for agent-runtime unit tests: real config, real tool catalog, fixture data,
in-memory recorder, and a deterministic clock, ID generator and monotonic timer."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from financial_docs_copilot.adapters.fixtures.json_fixtures import JsonFixtureSource
from financial_docs_copilot.adapters.memory.run_recorder import InMemoryRunRecorder
from financial_docs_copilot.agents.config import AgentsConfig, load_agents_config
from financial_docs_copilot.agents.tools.context import ToolContext, ToolDeps
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.core.clock import FixedClock
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.domain.access import Principal, Role
from unit.agents.support import (
    AGENTS_YAML,
    AS_OF,
    FIXTURES_ROOT,
    RUN_ID,
    FakeMonotonic,
    SpyFixtureSource,
)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def agents_config() -> AgentsConfig:
    return load_agents_config(
        AGENTS_YAML, tools=tool_catalog(), run_max_tokens=200_000, run_max_seconds=900
    )


@pytest.fixture
def fixtures() -> SpyFixtureSource:
    return SpyFixtureSource(JsonFixtureSource(FIXTURES_ROOT))


@pytest.fixture
def recorder() -> InMemoryRunRecorder:
    return InMemoryRunRecorder()


@pytest.fixture
def monotonic() -> FakeMonotonic:
    return FakeMonotonic()


@pytest.fixture
def tracer(recorder: InMemoryRunRecorder, monotonic: FakeMonotonic) -> Tracer:
    return Tracer(
        recorder,
        FixedClock(datetime(2026, 6, 30, 9, 0, tzinfo=UTC)),
        SequentialIdGenerator("rec"),
        monotonic=monotonic,
    )


async def _no_backoff(attempt: int) -> None:
    return None


@pytest.fixture
def registry(
    agents_config: AgentsConfig, tracer: Tracer, fixtures: SpyFixtureSource
) -> ToolRegistry:
    return ToolRegistry(
        tool_catalog().values(),
        agents_config,
        tracer=tracer,
        deps=ToolDeps(fixtures=fixtures),
        backoff=_no_backoff,
    )


@pytest.fixture
def make_ctx() -> Callable[..., ToolContext]:
    def _make(tenant: str = "tenant-a", role: Role = Role.ANALYST) -> ToolContext:
        principal = Principal(tenant_id=tenant, user_id=f"{tenant}-{role.value}", role=role)
        return ToolContext(tenant_id=tenant, principal=principal, as_of=AS_OF, run_id=RUN_ID)

    return _make


@pytest.fixture
def ctx(make_ctx: Callable[..., ToolContext]) -> ToolContext:
    return make_ctx()
