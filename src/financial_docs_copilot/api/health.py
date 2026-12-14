"""Liveness and readiness endpoints (M0-AT1)."""

from __future__ import annotations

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


class ReadinessRegistry:
    """Named dependency checks run by `/health/ready`. Empty in M0; later milestones add DB etc."""

    def __init__(self) -> None:
        self._checks: dict[str, ReadinessCheck] = {}

    def register(self, name: str, check: ReadinessCheck) -> None:
        self._checks[name] = check

    async def run(self) -> dict[str, str]:
        results: dict[str, str] = {}
        for name, check in self._checks.items():
            try:
                ok = await check()
            except Exception as exc:
                # Never surface the exception text: it may include hosts or credentials.
                log.warning("readiness_check_failed", check=name, error_type=type(exc).__name__)
                ok = False
            results[name] = "ok" if ok else "fail"
        return results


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
