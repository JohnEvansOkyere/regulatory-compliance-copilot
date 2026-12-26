"""Runs and approvals API on the in-memory runtime (M1-AT3, M1-AT8; INV-11, INV-13, INV-15)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from financial_docs_copilot.adapters.llm.scripted_mock import ScriptedMockLLM, ScriptEntry
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.core.security import Principal, Role, get_principal
from financial_docs_copilot.main import create_app
from graph.scripts import INTENT, change_script, gap_script, qa_script, report_script
from unit.agents.support import AML_V1, AML_V2, AS_OF

ANALYST = "dev-tenant-a-analyst"
OFFICER = "dev-tenant-a-compliance_officer"
OFFICER_B = "dev-tenant-b-compliance_officer"
GAP = {"request": {"kind": "gap_analysis", "policy_id": "pol-a-aml"}, "as_of": AS_OF.isoformat()}


def _auth(token: str, key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if key:
        headers["Idempotency-Key"] = key
    return headers


@pytest.fixture
def make_client(
    settings_factory: Callable[..., Any],
) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def _make(script: list[ScriptEntry] | None = None, **overrides: Any) -> TestClient:
        app = create_app(
            settings_factory(**overrides),
            id_generator=SequentialIdGenerator("id"),
            llm=ScriptedMockLLM(
                script
                if script is not None
                else [INTENT, *gap_script(), *qa_script(), *change_script(), *report_script()]
            ),
        )
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        clients.append(client)
        return client

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


def wait_status(
    client: TestClient, run_id: str, *wanted: str, token: str = ANALYST
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for _ in range(300):
        body = client.get(f"/api/v1/runs/{run_id}", headers=_auth(token)).json()
        if body.get("status") in wanted:
            return body
        time.sleep(0.01)
    raise AssertionError(f"run {run_id} stuck in {body.get('status')}")


def launch(client: TestClient, body: dict[str, Any], key: str, token: str = ANALYST) -> str:
    response = client.post("/api/v1/runs", json=body, headers=_auth(token, key))
    assert response.status_code == 202, response.text
    run_id: str = response.json()["run_id"]
    return run_id


# ---------------------------------------------------------------- M1-AT3 through the API


def test_m1_at3_pause_analyst_403_officer_resumes(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    run_id = launch(client, GAP, "k1")
    run = wait_status(client, run_id, "awaiting_human")
    assert len(run["summary"]["findings"]) == 3

    pending = client.get("/api/v1/approvals?status=pending", headers=_auth(ANALYST)).json()
    (approval,) = pending
    assert approval["interrupt"] == "review_findings"
    assert approval["run_id"] == run_id
    url = f"/api/v1/approvals/{approval['approval_id']}"

    denied = client.post(url, json={"decision": "approve"}, headers=_auth(ANALYST))
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"

    accepted = client.post(url, json={"decision": "approve"}, headers=_auth(OFFICER))
    assert accepted.status_code == 202
    run = wait_status(client, run_id, "completed")
    assert {f["review_status"] for f in run["summary"]["findings"]} == {"accepted"}
    assert run["ended_at"] is not None

    again = client.post(url, json={"decision": "approve"}, headers=_auth(OFFICER))
    assert again.status_code == 409
    assert client.get("/api/v1/approvals?status=pending", headers=_auth(ANALYST)).json() == []


def test_sod_refusal_is_403_and_audited(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    run_id = launch(client, GAP, "k1", token=OFFICER)  # the officer starts the run
    wait_status(client, run_id, "awaiting_human")
    (approval,) = client.get("/api/v1/approvals", headers=_auth(OFFICER)).json()
    response = client.post(
        f"/api/v1/approvals/{approval['approval_id']}",
        json={"decision": "approve"},
        headers=_auth(OFFICER),
    )
    assert response.status_code == 403
    assert response.json()["error"]["details"] == {"reason": "segregation_of_duties"}
    runtime = client.app.state.runtime  # type: ignore[attr-defined]
    events = [e.event_type for e in runtime.store.audit_events]
    assert "approval.refused" in events
    assert wait_status(client, run_id, "awaiting_human")["status"] == "awaiting_human"


def test_reject_without_reason_is_422(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    run_id = launch(client, GAP, "k1")
    wait_status(client, run_id, "awaiting_human")
    (approval,) = client.get("/api/v1/approvals", headers=_auth(OFFICER)).json()
    response = client.post(
        f"/api/v1/approvals/{approval['approval_id']}",
        json={"decision": "reject"},
        headers=_auth(OFFICER),
    )
    assert response.status_code == 422
    assert response.json()["error"]["details"] == {"reason": "reason_required"}


# ---------------------------------------------------------------- tenancy (INV-13)


def test_other_tenant_sees_404(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    run_id = launch(client, GAP, "k1")
    wait_status(client, run_id, "awaiting_human")
    assert client.get(f"/api/v1/runs/{run_id}", headers=_auth(OFFICER_B)).status_code == 404
    assert client.get("/api/v1/approvals", headers=_auth(OFFICER_B)).json() == []
    (approval,) = client.get("/api/v1/approvals", headers=_auth(OFFICER)).json()
    response = client.post(
        f"/api/v1/approvals/{approval['approval_id']}",
        json={"decision": "approve"},
        headers=_auth(OFFICER_B),
    )
    assert response.status_code == 404


# ---------------------------------------------------------------- M1-AT8


def test_m1_at8_run_lists_steps_with_trace_fields_and_no_raw_text(
    make_client: Callable[..., TestClient],
) -> None:
    client = make_client()
    run_id = launch(client, GAP, "k1")
    response = client.get(f"/api/v1/runs/{run_id}", headers=_auth(ANALYST))
    run = wait_status(client, run_id, "awaiting_human")
    steps = run["steps"]
    assert steps
    for step in steps:
        assert set(step) >= {
            "node", "tool", "model", "prompt_version", "tokens_in", "tokens_out", "latency_ms",
        }  # fmt: skip
    llm_steps = [s for s in steps if s["kind"] == "llm"]
    assert all(s["model"] == "scripted-mock" and s["prompt_version"] for s in llm_steps)
    assert {s["tool"] for s in steps if s["kind"] == "tool"} >= {
        "list_obligations",
        "search_policy",
    }
    assert run["totals"]["steps"] == len(steps)
    assert run["totals"]["tokens_in"] > 0
    body = json.dumps(run) + response.text
    for raw in (
        "five years after the account is closed",  # tenant policy text
        "keep records of customer identification",  # regulatory text
        "Policy 4.2 sets a retention period",  # model output
        "input_redacted",
    ):
        assert raw not in body


# ---------------------------------------------------------------- launcher rules


def test_idempotency(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    first = client.post("/api/v1/runs", json=GAP, headers=_auth(ANALYST, "same"))
    replay = client.post("/api/v1/runs", json=GAP, headers=_auth(ANALYST, "same"))
    assert first.json()["run_id"] == replay.json()["run_id"]
    assert replay.headers.get("Idempotent-Replayed") == "true"
    other = {**GAP, "as_of": "2026-07-01"}
    conflict = client.post("/api/v1/runs", json=other, headers=_auth(ANALYST, "same"))
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    missing = client.post("/api/v1/runs", json=GAP, headers=_auth(ANALYST))
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "bad_request"


def test_viewer_cannot_launch(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    response = client.post("/api/v1/runs", json=GAP, headers=_auth("dev-tenant-a-viewer", "k"))
    assert response.status_code == 403


def test_tenant_cannot_be_chosen_in_the_body(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    body = {**GAP, "tenant_id": "tenant-b"}
    response = client.post("/api/v1/runs", json=body, headers=_auth(ANALYST, "k"))
    assert response.status_code == 422


DEMO = {
    "APP_ENV": "demo",
    "AUTH_MODE": "oidc",
    "OIDC_ISSUER": "https://login.examplia.invalid",
    "OIDC_AUDIENCE": "api",
}


def test_launcher_is_dev_only(settings_factory: Callable[..., Any]) -> None:
    app: FastAPI = create_app(
        settings_factory(**DEMO),
        llm=ScriptedMockLLM([]),
    )

    async def officer() -> Principal:
        return Principal(tenant_id="tenant-a", user_id="u", role=Role.ADMIN)

    app.dependency_overrides[get_principal] = officer
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/v1/runs", json=GAP, headers={"Idempotency-Key": "k"})
    assert response.status_code == 404


# ---------------------------------------------------------------- other task types


def test_qa_run_completes_and_streams_events(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    body = {"request": {"kind": "qa", "question": "How long must records be kept?"}}
    run_id = launch(client, body, "k-qa")
    wait_status(client, run_id, "completed")
    with client.stream("GET", f"/api/v1/runs/{run_id}/events", headers=_auth(ANALYST)) as stream:
        lines = [line for line in stream.iter_lines() if line.startswith("data: ")]
    events = [json.loads(line.removeprefix("data: ")) for line in lines]
    nodes = [e["node"] for e in events if e["type"] == "node"]
    assert nodes == ["supervisor", "research", "citation_verifier", "supervisor"]
    assert events[-1] == {"type": "status", "status": "completed", "seq": events[-1]["seq"]}


def test_change_then_report_end_to_end(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    change = {
        "request": {
            "kind": "change_analysis",
            "from_version_id": AML_V1,
            "to_version_id": AML_V2,
        }
    }
    change_id = launch(client, change, "k-change")
    wait_status(client, change_id, "awaiting_human")

    report = {"request": {"kind": "report", "report_kind": "change", "source_run_id": change_id}}
    early = client.post("/api/v1/runs", json=report, headers=_auth(ANALYST, "k-report-early"))
    assert early.status_code == 409  # the source run isn't finished yet

    (approval,) = client.get("/api/v1/approvals?status=pending", headers=_auth(OFFICER)).json()
    client.post(
        f"/api/v1/approvals/{approval['approval_id']}",
        json={"decision": "approve"},
        headers=_auth(OFFICER),
    )
    wait_status(client, change_id, "completed")

    report_id = launch(client, report, "k-report")
    run = wait_status(client, report_id, "awaiting_human", "abstained")
    assert run["status"] == "awaiting_human"
    assert run["summary"]["report"]["status"] == "draft"


def test_unknown_run_and_approval_are_404(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    assert client.get("/api/v1/runs/nope", headers=_auth(ANALYST)).status_code == 404
    response = client.post(
        "/api/v1/approvals/nope", json={"decision": "approve"}, headers=_auth(OFFICER)
    )
    assert response.status_code == 404


def test_report_run_uses_its_source_runs_as_of(make_client: Callable[..., TestClient]) -> None:
    """RAG review: a report is judged as of the date its source run was assessed."""
    client = make_client()
    source_id = launch(client, GAP, "k-gap")
    wait_status(client, source_id, "awaiting_human")
    (approval,) = client.get("/api/v1/approvals?status=pending", headers=_auth(OFFICER)).json()
    client.post(
        f"/api/v1/approvals/{approval['approval_id']}",
        json={"decision": "approve"},
        headers=_auth(OFFICER),
    )
    wait_status(client, source_id, "completed")

    report = {"request": {"kind": "report", "report_kind": "gap", "source_run_id": source_id}}
    other_date = {**report, "as_of": "2026-12-01"}
    refused = client.post("/api/v1/runs", json=other_date, headers=_auth(ANALYST, "k-r1"))
    assert refused.status_code == 422
    report_id = launch(client, report, "k-r2")
    run = client.get(f"/api/v1/runs/{report_id}", headers=_auth(ANALYST)).json()
    assert run["as_of"] == GAP["as_of"]


# ------------------------------------------------- answer + context (dev-only, ADR-018)


def test_answer_returns_claims_beside_the_evidence_they_cite(
    make_client: Callable[..., TestClient],
) -> None:
    client = make_client()
    body = {"request": {"kind": "qa", "question": "How long must records be kept?"}}
    run_id = launch(client, body, "k-ans")
    wait_status(client, run_id, "completed")
    response = client.get(f"/api/v1/runs/{run_id}/answer", headers=_auth(ANALYST))
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["question"] == "How long must records be kept?"
    assert answer["answered"] is True
    assert answer["claims"], "the scripted answer has a claim"
    evidence = {e["evidence_id"]: e for e in answer["evidence"]}
    for claim in answer["claims"]:
        for cite in claim["citations"]:
            # INV-08: every quote shown sits inside the passage it cites.
            assert cite["quote"] in evidence[cite["evidence_id"]]["text"]
    assert all(e["provision_path"] and e["version_id"] for e in answer["evidence"])


def test_answer_is_tenant_scoped_and_qa_only(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    qa = launch(client, {"request": {"kind": "qa", "question": "Q?"}}, "k-ans2")
    wait_status(client, qa, "completed")
    other = client.get(f"/api/v1/runs/{qa}/answer", headers=_auth("dev-tenant-b-viewer"))
    assert other.status_code == 404  # INV-13: never reveal another tenant's run
    gap = launch(client, GAP, "k-ans3")
    wait_status(client, gap, "awaiting_human")
    not_qa = client.get(f"/api/v1/runs/{gap}/answer", headers=_auth(ANALYST))
    assert not_qa.status_code == 409
    assert client.get(f"/api/v1/runs/{qa}/answer").status_code == 401


def test_answer_is_dev_only(settings_factory: Callable[..., Any]) -> None:
    app: FastAPI = create_app(
        settings_factory(**DEMO),
        llm=ScriptedMockLLM([]),
    )

    async def viewer() -> Principal:
        return Principal(tenant_id="tenant-a", user_id="u", role=Role.VIEWER)

    app.dependency_overrides[get_principal] = viewer
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/api/v1/runs/any/answer").status_code == 404
