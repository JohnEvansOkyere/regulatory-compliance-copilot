"""The testing screen's HTTP client: auth header, idempotency keys, ID encoding, error envelope."""

from __future__ import annotations

import json

import httpx
import pytest
from ui.api_client import ApiClient, ApiError, dev_token


def _client(handler: httpx.MockTransport) -> ApiClient:
    return ApiClient("http://api.test", dev_token("tenant-a", "analyst"), transport=handler)


def test_sends_dev_token_and_drops_empty_filters() -> None:
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"instruments": []})

    _client(httpx.MockTransport(handle)).list_instruments(issuer="", status="in_force")
    assert seen[0].headers["Authorization"] == "Bearer dev-tenant-a-analyst"
    assert dict(seen[0].url.params) == {"status": "in_force"}


def test_post_launch_sends_fresh_idempotency_key_each_time() -> None:
    keys: list[str] = []

    def handle(req: httpx.Request) -> httpx.Response:
        keys.append(req.headers["Idempotency-Key"])
        assert json.loads(req.content) == {"request": {"kind": "qa", "question": "q"}}
        return httpx.Response(202, json={"run_id": "r1", "status": "running"})

    client = _client(httpx.MockTransport(handle))
    client.launch_run({"kind": "qa", "question": "q"})
    client.launch_run({"kind": "qa", "question": "q"})
    assert len(set(keys)) == 2


def test_ids_cannot_escape_their_path_segment() -> None:
    paths: list[str] = []

    def handle(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.raw_path.decode())
        return httpx.Response(200, json={})

    _client(httpx.MockTransport(handle)).get_run("../approvals")
    assert paths == ["/api/v1/runs/..%2Fapprovals"]


def test_error_envelope_becomes_api_error() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        body = {"error": {"code": "forbidden", "message": "No.", "details": {"reason": "x"}}}
        return httpx.Response(403, json=body)

    with pytest.raises(ApiError) as caught:
        _client(httpx.MockTransport(handle)).list_approvals()
    assert (caught.value.status, caught.value.code, caught.value.details) == (
        403,
        "forbidden",
        {"reason": "x"},
    )


def test_unreachable_api_is_reported_not_raised_raw() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ApiError) as caught:
        _client(httpx.MockTransport(handle)).health()
    assert caught.value.code == "connection_failed"
