"""M0-AT2: X-Correlation-ID is preserved or generated, and present on every response."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from financial_docs_copilot.core.correlation import CORRELATION_HEADER
from financial_docs_copilot.core.errors import NotFound


@pytest.fixture
def failing_app(app: FastAPI) -> FastAPI:
    @app.get("/_test/not-found")
    async def _not_found() -> None:
        raise NotFound("Widget not found")

    @app.get("/_test/boom")
    async def _boom() -> None:
        raise RuntimeError("kaboom")

    return app


@pytest.fixture
def failing_client(failing_app: FastAPI) -> TestClient:
    return TestClient(failing_app, raise_server_exceptions=False)


def test_m0_at2_preserves_incoming_correlation_id(client: TestClient) -> None:
    response = client.get("/health", headers={CORRELATION_HEADER: "req-abc.123"})

    assert response.headers[CORRELATION_HEADER] == "req-abc.123"


def test_m0_at2_generates_correlation_id_when_missing(client: TestClient) -> None:
    first = client.get("/health").headers[CORRELATION_HEADER]
    second = client.get("/health").headers[CORRELATION_HEADER]

    assert first
    assert second
    assert first != second


def test_m0_at2_replaces_unsafe_incoming_id(client: TestClient) -> None:
    # Header values end up in logs; anything that could forge log lines is replaced.
    unsafe = "x" * 300
    response = client.get("/health", headers={CORRELATION_HEADER: unsafe})

    assert response.headers[CORRELATION_HEADER] != unsafe
    assert response.headers[CORRELATION_HEADER]


@pytest.mark.parametrize(
    ("path", "status"),
    [("/_test/not-found", 404), ("/_test/boom", 500), ("/no-such-route", 404)],
)
def test_m0_at2_correlation_id_on_error_responses(
    failing_client: TestClient, path: str, status: int
) -> None:
    response = failing_client.get(path, headers={CORRELATION_HEADER: "err-trace-1"})

    assert response.status_code == status
    assert response.headers[CORRELATION_HEADER] == "err-trace-1"
    assert response.json()["error"]["correlation_id"] == "err-trace-1"


def test_m0_at2_generated_id_matches_envelope_on_500(failing_client: TestClient) -> None:
    response = failing_client.get("/_test/boom")

    header = response.headers[CORRELATION_HEADER]
    assert header
    assert response.json()["error"]["correlation_id"] == header
