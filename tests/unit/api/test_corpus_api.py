"""Regulatory corpus API on the in-memory runtime (M2: sync, instruments, versions, provisions).
The corpus is public read-only data for any authenticated role; only an admin can sync it."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.main import create_app
from financial_docs_copilot.services.ingestion.sync import PIPELINE_VERSION
from unit.services.ingestion._synthetic import MANIFEST, REPO_ROOT

ADMIN = "dev-tenant-a-admin"
ANALYST = "dev-tenant-a-analyst"
VIEWER_B = "dev-tenant-b-viewer"


def _auth(token: str, key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if key:
        headers["Idempotency-Key"] = key
    return headers


@pytest.fixture
def client(settings_factory: Callable[..., Any], tmp_path: Path) -> Iterator[TestClient]:
    settings = settings_factory(
        CORPUS_MANIFEST_PATH=str(MANIFEST),
        CORPUS_BASE_DIR=str(REPO_ROOT),
        STORAGE_ROOT=str(tmp_path / "storage"),
    )
    app = create_app(settings, id_generator=SequentialIdGenerator("id"))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _wait(client: TestClient, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        body: dict[str, Any] = client.get(
            f"/api/v1/corpus/sync/{job_id}", headers=_auth(ADMIN)
        ).json()
        if body["status"] != "running":
            return body
        time.sleep(0.05)
    raise AssertionError("sync did not finish")


def _sync(client: TestClient, key: str) -> dict[str, Any]:
    response = client.post("/api/v1/corpus/sync", headers=_auth(ADMIN, key))
    assert response.status_code == 202, response.text
    return _wait(client, response.json()["job_id"])


def test_only_an_admin_can_sync_and_a_key_is_required(client: TestClient) -> None:
    assert client.post("/api/v1/corpus/sync", headers=_auth(ANALYST, "k")).status_code == 403
    assert client.post("/api/v1/corpus/sync").status_code == 401
    response = client.post("/api/v1/corpus/sync", headers=_auth(ADMIN))
    assert response.status_code == 400


def test_sync_then_browse_instruments_versions_and_provisions(client: TestClient) -> None:
    job = _sync(client, "first")
    assert job["status"] == "succeeded"
    assert job["report"]["pipeline_version"] == PIPELINE_VERSION

    # idempotent replay returns the same job; a second sync with a new key is a no-op
    replay = client.post("/api/v1/corpus/sync", headers=_auth(ADMIN, "first"))
    assert replay.headers.get("Idempotent-Replayed") == "true"
    again = _sync(client, "second")
    assert {i["outcome"] for i in again["report"]["items"]} == {"unchanged"}

    listed = client.get("/api/v1/instruments", headers=_auth(VIEWER_B)).json()["instruments"]
    assert {i["instrument_id"] for i in listed} >= {"syn-act", "syn-kyc", "syn-notice-01"}

    on_date = client.get(
        "/api/v1/instruments", params={"as_of": "2025-06-30"}, headers=_auth(VIEWER_B)
    ).json()["instruments"]
    states = {i["instrument_id"]: i["as_of"]["state"] for i in on_date}
    assert states["syn-kyc"] == "in_force"
    assert states["syn-guideline-onboarding"] == "not_in_force"  # draft
    assert states["syn-circular-undated"] == "needs_review"  # no stated date

    drafts = client.get(
        "/api/v1/instruments", params={"status": "draft"}, headers=_auth(VIEWER_B)
    ).json()["instruments"]
    assert [i["instrument_id"] for i in drafts] == ["syn-guideline-onboarding"]

    versions = client.get("/api/v1/instruments/syn-kyc/versions", headers=_auth(VIEWER_B))
    assert versions.status_code == 200
    rows = versions.json()["versions"]
    assert [v["version_label"] for v in rows] == ["2024", "2025"]
    assert all(v["current"] and v["sha256"] and v["provision_count"] > 0 for v in rows)

    act = client.get("/api/v1/instruments/syn-act/versions", headers=_auth(VIEWER_B)).json()
    assert act["versions"][0]["flagged_count"] == 1


def test_provision_detail_has_ancestors_definitions_and_references(client: TestClient) -> None:
    _sync(client, "k")
    rows = client.get("/api/v1/instruments/syn-act/versions", headers=_auth(VIEWER_B)).json()
    version_id = rows["versions"][0]["version_id"]
    store = client.app.state.runtime.corpus.store  # type: ignore[attr-defined]
    assert client.portal is not None
    provisions = client.portal.call(store.provisions, version_id)
    pid = next(p.id for p in provisions if p.path == "Part III > s.8")
    response = client.get(f"/api/v1/provisions/{pid}", headers=_auth(VIEWER_B))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["path"] == "Part III > s.8"
    assert [a["path"] for a in body["ancestors"]] == ["Part III"]
    assert any(d["term"] == "bank" for d in body["definitions_in_scope"])
    assert any(not r["resolved"] for r in body["cross_references"])
    assert body["text"].startswith(body["heading"] or "")
    assert client.get("/api/v1/provisions/nope", headers=_auth(VIEWER_B)).status_code == 404
    assert (
        client.get("/api/v1/instruments/nope/versions", headers=_auth(VIEWER_B)).status_code == 404
    )


def test_broken_manifest_fails_the_job_without_details_leaking(
    settings_factory: Callable[..., Any], tmp_path: Path
) -> None:
    bad = tmp_path / "manifest.yaml"
    bad.write_text("schema_version: 2\ninstruments: []\n", encoding="utf-8")
    settings = settings_factory(
        CORPUS_MANIFEST_PATH=str(bad), STORAGE_ROOT=str(tmp_path / "storage")
    )
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        response = c.post("/api/v1/corpus/sync", headers=_auth(ADMIN, "k"))
        job = _wait(c, response.json()["job_id"])
    assert job["status"] == "failed"
    assert job["error"].startswith("manifest problem")
    assert "Traceback" not in job["error"]


def test_the_corpus_is_synced_at_startup_when_empty(
    settings_factory: Callable[..., Any], tmp_path: Path
) -> None:
    settings = settings_factory(STORAGE_ROOT=str(tmp_path / "storage"))  # default manifest
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        listed = c.get("/api/v1/instruments", headers=_auth(VIEWER_B)).json()["instruments"]
    assert "syn-aml" in {i["instrument_id"] for i in listed}

    off = settings_factory(STORAGE_ROOT=str(tmp_path / "s2"), CORPUS_SYNC_ON_STARTUP="false")
    with TestClient(create_app(off), raise_server_exceptions=False) as c:
        assert c.get("/api/v1/instruments", headers=_auth(VIEWER_B)).json()["instruments"] == []
