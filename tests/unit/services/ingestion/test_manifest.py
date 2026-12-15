"""Corpus manifest schema (ADR-007): the real manifest validates; mistakes are refused."""

from __future__ import annotations

from pathlib import Path

import pytest

from financial_docs_copilot.services.ingestion.manifest import (
    ManifestError,
    derive_aliases,
    load_manifest,
    parse_manifest,
    resolve_local_path,
    to_metadata,
)

from ._synthetic import MANIFEST, REPO_ROOT

REAL = REPO_ROOT / "data" / "corpus" / "manifest.yaml"

ENTRY = """
schema_version: 1
instruments:
  - id: x-act
    issuer: Parliament
    instrument_type: act
    title: "Some Act, 2020 (Act 1)"
    reference_no: "Act 1"
    jurisdiction: GH
    versions:
      - version_label: "2020"
        status: in_force
        verified: false
        source_url: {url}
        allowed_domain: www.bog.gov.gh
{extra}
"""


def _manifest(url: str = '"https://www.bog.gov.gh/a.pdf"', extra: str = "") -> str:
    return ENTRY.format(url=url, extra=extra)


def test_the_real_manifest_validates_and_is_unverified() -> None:
    manifest = load_manifest(REAL)
    versions = [v for i in manifest.instruments for v in i.versions]
    assert len(manifest.instruments) >= 5
    assert all(v.verified is False for v in versions)  # owner verification pending
    assert all(v.sha256 for v in versions if v.local_path)


def test_the_synthetic_manifest_validates() -> None:
    assert len(load_manifest(MANIFEST).instruments) == 6


@pytest.mark.parametrize(
    ("url", "extra", "problem"),
    [
        ('"http://www.bog.gov.gh/a.pdf"', "", "https"),
        ('"https://evil.example/a.pdf"', "", "allowed_domain"),
        ('"https://www.bog.gov.gh/a.pdf"', "        surprise_field: 1", "Extra inputs"),
        (
            '"https://www.bog.gov.gh/a.pdf"',
            "        local_path: ../../etc/passwd\n        sha256: " + "a" * 64,
            "..",
        ),
        ('"https://www.bog.gov.gh/a.pdf"', "        local_path: data/x.pdf", "sha256"),
        ('"https://www.bog.gov.gh/a.pdf"', "        sha256: NOTHEX", "sha256"),
        ('"https://www.bog.gov.gh/a.pdf"', "        effective_from: 2020-02-30", "invalid value"),
    ],
)
def test_invalid_entries_are_refused(url: str, extra: str, problem: str) -> None:
    with pytest.raises(ManifestError, match=problem):
        parse_manifest(_manifest(url, extra))


def test_invalid_yaml_is_refused() -> None:
    with pytest.raises(ManifestError, match="YAML"):
        parse_manifest("schema_version: [1")


def test_local_path_cannot_escape_the_base_directory(tmp_path: Path) -> None:
    (tmp_path / "inside").mkdir()
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"x")
    (tmp_path / "inside" / "link.pdf").symlink_to(outside)
    with pytest.raises(ManifestError, match="escapes"):
        resolve_local_path(tmp_path / "inside", "link.pdf")
    assert resolve_local_path(tmp_path, "outside.pdf") == outside.resolve()


def test_metadata_keeps_missing_dates_missing() -> None:
    manifest = load_manifest(REAL)
    sgn = next(i for i in manifest.instruments if i.id == "bog-sgn-ghana-card")
    latest = to_metadata(sgn.versions[-1])
    assert latest.effective_from is None
    assert latest.effective_from_text == "comes into effect from the date of issue"
    assert latest.relations[0].target_key == "bog-sgn-ghana-card@June 2022"


def test_metadata_fingerprint_changes_with_any_field() -> None:
    a = to_metadata(load_manifest(MANIFEST).instruments[0].versions[0])
    assert a.fingerprint() == a.model_copy().fingerprint()
    assert a.fingerprint() != a.model_copy(update={"verified": False}).fingerprint()


def test_aliases_come_from_titles_and_ambiguous_ones_are_dropped() -> None:
    aliases, conflicts = derive_aliases(load_manifest(REAL))
    assert aliases["Act 930"] == "gh-act-930"
    assert aliases["Banks and Specialised Deposit-Taking Institutions Act"] == "gh-act-930"
    assert "Anti-Money Laundering Act" not in aliases  # Acts 749 and 1044 share the name
    assert any("Anti-Money Laundering Act" in c for c in conflicts)
    assert aliases["Act 1044"] == "gh-act-1044"


def test_metadata_fingerprint_ignores_key_order() -> None:
    a = to_metadata(load_manifest(MANIFEST).instruments[0].versions[0])
    reordered = dict(reversed(list(a.manifest_entry.items())))
    assert a.fingerprint() == a.model_copy(update={"manifest_entry": reordered}).fingerprint()
