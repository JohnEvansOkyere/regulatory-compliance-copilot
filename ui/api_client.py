"""Thin HTTP client for the RegComply GH API, used by the Streamlit testing screen.

The screen only ever talks to the public API, never to the database or the Python services
directly, so it sees exactly what any other client would (tenant scoping, roles, INV-13).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8000"

# Dev-only bearer tokens (see core/security.py). They only work when APP_ENV is development/test.
TENANTS = ("tenant-a", "tenant-b")
ROLES = ("viewer", "analyst", "compliance_officer", "admin")


def dev_token(tenant: str, role: str) -> str:
    return f"dev-{tenant}-{role}"


@dataclass(frozen=True)
class ApiError(Exception):
    """An error response, in the API's stable envelope, or a connection failure."""

    status: int
    code: str
    message: str
    details: dict[str, Any]

    def __str__(self) -> str:
        return f"{self.status} {self.code}: {self.message}"


@dataclass(frozen=True)
class ApiResult:
    data: Any
    status: int
    replayed: bool = False


class ApiClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ plumbing

    def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        idempotent: bool = False,
    ) -> ApiResult:
        headers = {"Idempotency-Key": str(uuid.uuid4())} if idempotent else {}
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        try:
            resp = self._client.request(method, path, params=clean, json=json, headers=headers)
        except httpx.HTTPError as exc:
            raise ApiError(0, "connection_failed", f"Could not reach the API: {exc}", {}) from None
        if resp.status_code >= 400:
            raise _to_error(resp)
        data = resp.json() if resp.content else None
        return ApiResult(
            data=data,
            status=resp.status_code,
            replayed=resp.headers.get("Idempotent-Replayed") == "true",
        )

    # ------------------------------------------------------------------ endpoints

    def health(self) -> ApiResult:
        return self._send("GET", "/health")

    def list_instruments(
        self,
        *,
        issuer: str | None = None,
        instrument_type: str | None = None,
        status: str | None = None,
        as_of: str | None = None,
    ) -> ApiResult:
        params = {"issuer": issuer, "type": instrument_type, "status": status, "as_of": as_of}
        return self._send("GET", "/api/v1/instruments", params=params)

    def list_versions(self, instrument_id: str) -> ApiResult:
        return self._send("GET", f"/api/v1/instruments/{_seg(instrument_id)}/versions")

    def get_provision(self, provision_id: str) -> ApiResult:
        return self._send("GET", f"/api/v1/provisions/{_seg(provision_id)}")

    def start_sync(self) -> ApiResult:
        return self._send("POST", "/api/v1/corpus/sync", idempotent=True)

    def get_sync(self, job_id: str) -> ApiResult:
        return self._send("GET", f"/api/v1/corpus/sync/{_seg(job_id)}")

    def launch_run(self, request: dict[str, Any], as_of: str | None = None) -> ApiResult:
        body: dict[str, Any] = {"request": request}
        if as_of:
            body["as_of"] = as_of
        return self._send("POST", "/api/v1/runs", json=body, idempotent=True)

    def get_run(self, run_id: str) -> ApiResult:
        return self._send("GET", f"/api/v1/runs/{_seg(run_id)}")

    def get_answer(self, run_id: str) -> ApiResult:
        """A Q&A run's answer and the regulation passages it used (dev-only endpoint)."""
        return self._send("GET", f"/api/v1/runs/{_seg(run_id)}/answer")

    def list_approvals(self, status: str | None = None) -> ApiResult:
        return self._send("GET", "/api/v1/approvals", params={"status": status})

    def decide(
        self,
        approval_id: str,
        decision: str,
        reason: str | None = None,
        edits: list[dict[str, str]] | None = None,
    ) -> ApiResult:
        body: dict[str, Any] = {"decision": decision, "edits": edits or []}
        if reason:
            body["reason"] = reason
        return self._send("POST", f"/api/v1/approvals/{_seg(approval_id)}", json=body)


def _seg(value: str) -> str:
    """Encode one path segment so an ID can't change which endpoint is called."""
    return quote(value.strip(), safe="")


def _to_error(resp: httpx.Response) -> ApiError:
    try:
        err = resp.json().get("error", {})
    except ValueError:
        err = {}
    return ApiError(
        status=resp.status_code,
        code=str(err.get("code", "http_error")),
        message=str(err.get("message", resp.reason_phrase)),
        details=dict(err.get("details") or {}),
    )
