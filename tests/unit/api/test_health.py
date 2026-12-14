"""M0-AT1 plus readiness behaviour."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from financial_docs_copilot import __version__
from financial_docs_copilot.api.health import ReadinessRegistry


def test_m0_at1_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "app": "regcomply-gh",
        "version": __version__,
        "env": "test",
    }


def test_ready_with_no_checks_registered_is_ready(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {}}


def test_ready_reports_failing_check_as_503_without_leaking_error_text(
    app: FastAPI, client: TestClient
) -> None:
    async def healthy() -> bool:
        return True

    async def broken() -> bool:
        raise ConnectionError("password=hunter2 host=db.internal")

    registry: ReadinessRegistry = app.state.readiness
    registry.register("storage", healthy)
    registry.register("database", broken)

    response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "dependency_unavailable"
    assert body["error"]["details"] == {"checks": {"storage": "ok", "database": "fail"}}
    assert "hunter2" not in response.text
    assert "db.internal" not in response.text
