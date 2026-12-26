"""M0-AT1 plus readiness behaviour."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from financial_docs_copilot import __version__
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.api import health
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


def test_ready_checks_the_configured_dependencies(client: TestClient) -> None:
    """In memory with dev tokens, file storage is the only dependency."""
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"storage": "ok"}}


def test_ready_fails_when_storage_becomes_unusable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreachable(_self: LocalBlobStorage) -> bool:
        raise OSError("/secret/path is gone")

    monkeypatch.setattr(LocalBlobStorage, "ready", unreachable)
    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["error"]["details"] == {"checks": {"storage": "fail"}}
    assert "secret" not in response.text


def test_a_hung_dependency_fails_the_check_instead_of_hanging(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hung() -> bool:
        await asyncio.Event().wait()
        return True

    monkeypatch.setattr(health, "CHECK_TIMEOUT_SECONDS", 0.05)
    app.state.readiness.register("database", hung)
    response = client.get("/health/ready")

    assert response.json()["error"]["details"]["checks"]["database"] == "fail"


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


async def _probe_many(registry: ReadinessRegistry) -> list[dict[str, str]]:
    return await asyncio.gather(*(registry.run() for _ in range(50)))


def test_many_probes_share_one_run_and_its_result() -> None:
    """The endpoint needs no login: a flood of probes must not become a flood of checks."""
    calls = 0

    async def slow() -> bool:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return True

    async def scenario() -> None:
        registry = ReadinessRegistry()
        registry.register("database", slow)
        assert await _probe_many(registry) == [{"database": "ok"}] * 50
        await registry.run()
        assert calls == 1
        registry.cache_seconds = 0
        await registry.run()
        assert calls == 2

    asyncio.run(scenario())
