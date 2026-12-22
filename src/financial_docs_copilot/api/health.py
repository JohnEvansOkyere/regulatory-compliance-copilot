"""Liveness and readiness endpoints (M0-AT1)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from financial_docs_copilot import __version__
from financial_docs_copilot.core.config import Settings, get_settings
from financial_docs_copilot.core.errors import DependencyUnavailable

log = structlog.get_logger(__name__)

ReadinessCheck = Callable[[], Awaitable[bool]]
CACHE_SECONDS = 5.0  # the endpoint needs no login, so callers must not multiply the work
CHECK_TIMEOUT_SECONDS = 3.0  # below a load balancer's usual 5 s limit


class ReadinessRegistry:
    """Named dependency checks run by `/health/ready`. The app registers one for each dependency
    it was configured with (database, file storage, login provider) when it starts."""

    def __init__(self) -> None:
        self._checks: dict[str, ReadinessCheck] = {}
        self.cache_seconds = CACHE_SECONDS
        self._last: tuple[float, dict[str, str]] | None = None
        self._running: asyncio.Task[dict[str, str]] | None = None

    def register(self, name: str, check: ReadinessCheck) -> None:
        self._checks[name] = check
        self._last = None

    async def run(self) -> dict[str, str]:
        """The latest results: at most `cache_seconds` old, and one run shared by all callers."""
        if self._last is not None and time.monotonic() - self._last[0] < self.cache_seconds:
            return self._last[1]
        if self._running is None or self._running.done():
            self._running = asyncio.create_task(self._run_all(), name="readiness")
        return await asyncio.shield(self._running)

    async def _run_all(self) -> dict[str, str]:
        """Every check at once, each with a time limit, so one hung dependency can't hang the
        endpoint."""
        names = list(self._checks)
        passed = await asyncio.gather(*(self._run_one(name) for name in names))
        results = {n: "ok" if ok else "fail" for n, ok in zip(names, passed, strict=True)}
        self._last = (time.monotonic(), results)
        return results

    async def _run_one(self, name: str) -> bool:
        try:
            async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
                return await self._checks[name]()
        except Exception as exc:
            # Never surface the exception text: it may include hosts or credentials.
            log.warning("readiness_check_failed", check=name, error_type=type(exc).__name__)
            return False


class HealthResponse(BaseModel):
    status: Literal["ok"]
    app: str
    version: str
    env: str


class ReadinessResponse(BaseModel):
    status: Literal["ready"]
    checks: dict[str, str]


router = APIRouter(tags=["health"])


@router.get("/health")
async def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    return HealthResponse(
        status="ok", app=settings.app_name, version=__version__, env=settings.app_env.value
    )


@router.get(
    "/health/ready",
    responses={503: {"description": "One or more dependency checks failed"}},
)
async def ready(request: Request) -> ReadinessResponse:
    registry: ReadinessRegistry = request.app.state.readiness
    checks = await registry.run()
    if any(result != "ok" for result in checks.values()):
        raise DependencyUnavailable(details={"checks": checks})
    return ReadinessResponse(status="ready", checks=checks)
