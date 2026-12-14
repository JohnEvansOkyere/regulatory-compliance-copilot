"""M0-AT3: stable error envelope; unexpected errors leak no internals."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from financial_docs_copilot.core.errors import Conflict, NotFound


class _Payload(BaseModel):
    policy_text: str
    pages: int


@pytest.fixture
def error_client(app: FastAPI) -> TestClient:
    @app.get("/_test/not-found")
    async def _not_found() -> None:
        raise NotFound("Instrument not found", details={"instrument_id": "inst-1"})

    @app.get("/_test/conflict")
    async def _conflict() -> None:
        raise Conflict()

    @app.get("/_test/boom")
    async def _boom() -> None:
        raise RuntimeError("secret internal detail in /srv/app/thing.py")

    @app.post("/_test/validate")
    async def _validate(payload: _Payload) -> dict[str, int]:
        return {"pages": payload.pages}

    return TestClient(app, raise_server_exceptions=False)


def test_m0_at3_not_found_returns_envelope(error_client: TestClient) -> None:
    response = error_client.get("/_test/not-found")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "Instrument not found"
    assert error["details"] == {"instrument_id": "inst-1"}
    assert error["correlation_id"]
    assert set(response.json()) == {"error"}


def test_default_message_used_when_none_given(error_client: TestClient) -> None:
    response = error_client.get("/_test/conflict")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"
    assert response.json()["error"]["message"]


def test_m0_at3_runtime_error_is_internal_error_without_traceback(
    error_client: TestClient,
) -> None:
    response = error_client.get("/_test/boom")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["details"] == {}
    for leak in ("Traceback", "RuntimeError", "secret internal detail", ".py", 'File "'):
        assert leak not in response.text


def test_unknown_route_uses_envelope(error_client: TestClient) -> None:
    response = error_client.get("/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_request_validation_error_uses_envelope_and_does_not_echo_input(
    error_client: TestClient,
) -> None:
    response = error_client.post(
        "/_test/validate", json={"policy_text": "CONFIDENTIAL CLAUSE", "pages": "many"}
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["errors"][0]["loc"] == ["body", "pages"]
    assert "CONFIDENTIAL CLAUSE" not in response.text
    assert "many" not in response.text


def test_wrong_method_is_405_envelope_with_allow_header(error_client: TestClient) -> None:
    response = error_client.delete("/_test/not-found")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert "GET" in response.headers["Allow"]
