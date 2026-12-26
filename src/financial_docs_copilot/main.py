"""FastAPI app factory.

`create_app()` builds the app from explicit dependencies, which is what tests use. The module-level
`app` (used by `make run`, i.e. `uvicorn financial_docs_copilot.main:app`) is created lazily on
first access, so importing this module, as tests do, never reads the developer's `.env`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from financial_docs_copilot import __version__
from financial_docs_copilot.agents.config import load_agents_config
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.api import approvals, conversations, corpus, health, runs, search
from financial_docs_copilot.bootstrap import build_token_verifier, open_runtime
from financial_docs_copilot.core.clock import Clock, SystemClock
from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.core.correlation import CorrelationIdMiddleware
from financial_docs_copilot.core.errors import register_error_handlers
from financial_docs_copilot.core.ids import IdGenerator, UuidGenerator
from financial_docs_copilot.core.logging import configure_logging
from financial_docs_copilot.core.rate_limit import RateLimiter
from financial_docs_copilot.ports.identity import TokenVerifier
from financial_docs_copilot.ports.llm import LLMProvider


def create_app(
    settings: Settings | None = None,
    *,
    clock: Clock | None = None,
    id_generator: IdGenerator | None = None,
    llm: LLMProvider | None = None,
    token_verifier: TokenVerifier | None = None,
) -> FastAPI:
    settings = settings or Settings()
    id_generator = id_generator or UuidGenerator()
    configure_logging(settings)
    # Fail fast on an invalid agent contract (INV-10): the app does not start.
    agents_config = load_agents_config(
        settings.agent_config_path,
        tools=tool_catalog(),
        run_max_tokens=settings.run_max_tokens,
        run_max_seconds=settings.run_max_seconds,
    )

    clock = clock or SystemClock()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # The agent runtime (store, checkpointer, graph, runner) lives as long as the app.
        async with open_runtime(
            settings, agents_config, clock=clock, ids=id_generator, llm=llm
        ) as runtime:
            app.state.runtime = runtime
            for name, check in runtime.checks.items():
                app.state.readiness.register(name, check)
            verifier: TokenVerifier | None = app.state.token_verifier
            if verifier is not None:
                app.state.readiness.register("login", verifier.ready)
            try:
                yield
            finally:
                if verifier is not None:
                    await verifier.aclose()
        app.state.runtime = None

    app = FastAPI(
        lifespan=lifespan,
        title="RegComply GH",
        version=__version__,
        description=(
            "Regulatory compliance copilot (demonstrator). Outputs are suggestions for qualified "
            "human review, never compliance determinations."
        ),
    )
    app.state.settings = settings
    app.state.agents_config = agents_config
    app.state.clock = clock
    app.state.runtime = None
    app.state.ask_limiter = RateLimiter(settings.ask_rate_per_minute)
    app.state.token_verifier = token_verifier or build_token_verifier(settings)
    app.state.id_generator = id_generator
    app.state.readiness = health.ReadinessRegistry()

    app.add_middleware(CorrelationIdMiddleware, id_generator=id_generator)
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(runs.router)
    app.include_router(approvals.router)
    app.include_router(conversations.router)
    app.include_router(corpus.router)
    app.include_router(search.router)
    return app


_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
