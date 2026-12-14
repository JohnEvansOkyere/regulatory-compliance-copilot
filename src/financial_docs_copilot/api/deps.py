"""FastAPI dependencies for the agent runtime."""

from __future__ import annotations

from starlette.requests import HTTPConnection

from financial_docs_copilot.agents.runner import Runner
from financial_docs_copilot.core.errors import DependencyUnavailable


def get_runner(conn: HTTPConnection) -> Runner:
    runtime = getattr(conn.app.state, "runtime", None)
    if runtime is None:
        raise DependencyUnavailable()
    runner: Runner = runtime.runner
    return runner
