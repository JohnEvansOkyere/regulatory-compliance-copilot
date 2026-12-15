"""`POST /api/v1/search` on the in-memory runtime (M3): ranked evidence with provenance and a
trace ID, in-force only, tenant from the token (never the body), no scores."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.main import create_app
from unit.services.ingestion._synthetic import MANIFEST, REPO_ROOT

VIEWER = {"Authorization": "Bearer dev-tenant-a-viewer"}


@pytest.fixture
def client(settings_factory: Callable[..., Any], tmp_path: Path) -> Iterator[TestClient]:
    settings = settings_factory(
        CORPUS_MANIFEST_PATH=str(MANIFEST),
        CORPUS_BASE_DIR=str(REPO_ROOT),
        STORAGE_ROOT=str(tmp_path / "storage"),
        CORPUS_SYNC_ON_STARTUP="true",
    )
    app = create_app(settings, id_generator=SequentialIdGenerator("id"))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _search(client: TestClient, **body: Any) -> Any:
    return client.post("/api/v1/search", json=body, headers=VIEWER)


def test_search_returns_in_force_evidence_with_provenance_and_trace(client: TestClient) -> None:
    before = _search(client, query="how long must transaction records be kept", as_of="2025-12-31")
    after = _search(client, query="how long must transaction records be kept", as_of="2026-01-01")
    assert before.status_code == 200 and after.status_code == 200, after.text
    b, a = before.json(), after.json()
    assert a["retrieval_trace_id"] and a["as_of"] == "2026-01-01"
    assert any(h["path"] == "s.6 > 6.2" and h["instrument_id"] == "syn-kyc" for h in b["hits"])
    assert not any(h["path"] == "s.6 > 6.2" and h["instrument_id"] == "syn-kyc" for h in a["hits"])
    assert any("ten years" in h["text"] for h in a["hits"])
    hit = a["hits"][0]
    assert hit["rank"] == 1 and hit["role"] == "hit"
    assert {"provision_id", "version_id", "page", "char_start", "char_end"} <= hit.keys()
    assert not any("score" in k or "confidence" in k for k in hit)  # INV-09
    assert "not confidence" in a["note"]


def test_direct_reference_is_first(client: TestClient) -> None:
    body = _search(client, query="section 3(2)(c) of the Act", as_of="2026-06-01").json()
    assert body["hits"][0]["path"] == "Part II > s.3 > (2)(c)"
    assert body["hits"][0]["matched_reference"] == "s.3 > (2)(c)"


def test_as_of_defaults_to_today(client: TestClient) -> None:
    body = _search(client, query="licence").json()
    assert body["as_of"]  # the app clock's date (UTC)


def test_tenant_cannot_be_chosen_in_the_body(client: TestClient) -> None:
    response = _search(client, query="records", tenant_id="tenant-b")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_authentication_and_limits(client: TestClient) -> None:
    assert client.post("/api/v1/search", json={"query": "records"}).status_code == 401
    assert _search(client, query="").status_code == 422
    assert _search(client, query="records", top_k=51).status_code == 422
    assert _search(client, query="x" * 2001).status_code == 422
