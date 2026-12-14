"""JSON fixture source: tenant isolation is structural (INV-13)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from financial_docs_copilot.adapters.fixtures.json_fixtures import JsonFixtureSource

ROOT = Path(__file__).resolve().parents[2] / "fixtures" / "m1"


def test_tenant_reads_only_its_own_directory() -> None:
    source = JsonFixtureSource(ROOT)
    a = source.tenant("policy_segments", "tenant-a")
    b = source.tenant("policy_segments", "tenant-b")
    assert {r["policy_id"] for r in a} == {"pol-a-aml"}
    assert {r["policy_id"] for r in b} == {"pol-b-aml"}
    assert "TENANT-B" not in json.dumps(list(a))


@pytest.mark.parametrize("name", ["../tenant-b", "tenant-a/../tenant-b", "", "A B", "x" * 80])
def test_unsafe_names_rejected(name: str) -> None:
    source = JsonFixtureSource(ROOT)
    with pytest.raises(ValueError, match="invalid fixture name"):
        source.tenant("policy_segments", name)
    with pytest.raises(ValueError, match="invalid fixture name"):
        source.public(name)


def test_missing_collection_is_empty() -> None:
    assert JsonFixtureSource(ROOT).tenant("policies", "tenant-zzz") == ()


def test_malformed_fixture_rejected(tmp_path: Path) -> None:
    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "bad.json").write_text('{"not": "a list"}', encoding="utf-8")
    with pytest.raises(ValueError, match="list of objects"):
        JsonFixtureSource(tmp_path).public("bad")
