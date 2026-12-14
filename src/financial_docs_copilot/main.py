"""FastAPI app factory.

`create_app()` builds the app from explicit dependencies, which is what tests use. The module-level
`app` (used by `make run`, i.e. `uvicorn financial_docs_copilot.main:app`) is created lazily on
first access, so importing this module, as tests do, never reads the developer's `.env`.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from financial_docs_copilot import __version__
from financial_docs_copilot.agents.config import load_agents_config
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.api import health
from financial_docs_copilot.core.clock import Clock, SystemClock
from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.core.correlation import CorrelationIdMiddleware
from financial_docs_copilot.core.errors import register_error_handlers
from financial_docs_copilot.core.ids import IdGenerator, UuidGenerator
from financial_docs_copilot.core.logging import configure_logging


def create_app(
    settings: Settings | None = None,
    *,
    clock: Clock | None = None,
    id_generator: IdGenerator | None = None,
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

    app = FastAPI(
        title="RegComply GH",
        version=__version__,
        description=(
            "Regulatory compliance copilot (demonstrator). Outputs are suggestions for qualified "
            "human review, never compliance determinations."
        ),
    )
    app.state.settings = settings
    app.state.agents_config = agents_config
    app.state.clock = clock or SystemClock()
    app.state.id_generator = id_generator
    app.state.readiness = health.ReadinessRegistry()

    app.add_middleware(CorrelationIdMiddleware, id_generator=id_generator)
    register_error_handlers(app)
    app.include_router(health.router)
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
