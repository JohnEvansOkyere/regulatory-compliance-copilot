"""M2-AT5: re-syncing the same manifest is a no-op (hashes); a changed file creates a new
version, never an overwrite. Plus the other sync outcomes."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.domain.corpus import (
    IngestionState,
    SyncOutcome,
    build_catalogue,
    current_versions,
)
from financial_docs_copilot.domain.versioning import ReviewReason, resolve_in_force
from financial_docs_copilot.services.ingestion import sync as sync_module

from ._synthetic import MANIFEST, REPO_ROOT, SYNTHETIC, sync_synthetic

pytestmark = pytest.mark.anyio

Out = SyncOutcome
FILE_KEYS = {
    "syn-act@2024",
    "syn-aml@2024",
    "syn-aml@2026",
    "syn-kyc@2024",
    "syn-kyc@2025",
    "syn-notice-01@2025",
    "syn-guideline-onboarding@2026-draft",
}


def _outcomes(report) -> dict[str, SyncOutcome]:  # type: ignore[no-untyped-def]
    return {i.manifest_key: i.outcome for i in report.items}


def _copy_corpus(tmp_path: Path) -> tuple[Path, str]:
    """A private copy of the synthetic corpus (base dir + manifest text) that tests may edit."""
    base = tmp_path / "repo"
    shutil.copytree(SYNTHETIC, base / "tests" / "fixtures" / "synthetic_regulator")
    return base, MANIFEST.read_text("utf-8")


async def test_first_sync_ingests_every_file_and_registers_the_rest(tmp_path: Path) -> None:
    store = InMemoryCorpusStore()
    report = await sync_synthetic(store, tmp_path / "blobs")
    outcomes = _outcomes(report)
    assert {k for k, o in outcomes.items() if o is Out.CREATED} == FILE_KEYS
    assert {k for k, o in outcomes.items() if o is Out.REGISTERED_WITHOUT_FILE} == {
        "syn-circular-old@2019",
        "syn-circular-undated@2023",
    }
    act = next(i for i in report.items if i.manifest_key == "syn-act@2024")
    assert (act.provision_count, act.flagged_count, act.unresolved_reference_count) == (47, 1, 2)
    assert act.ingestion_state is IngestionState.PARSED
    assert report.warnings == ()


async def test_resync_is_a_no_op(tmp_path: Path) -> None:
    store = InMemoryCorpusStore()
    await sync_synthetic(store, tmp_path / "blobs")
    before = await store.list_versions()
    report = await sync_synthetic(store, tmp_path / "blobs")
    assert set(_outcomes(report).values()) == {Out.UNCHANGED}
    after = await store.list_versions()
    assert after == before  # same rows, same metadata, same timestamps


async def test_changed_file_creates_a_new_version_and_keeps_the_old(tmp_path: Path) -> None:
    base, text = _copy_corpus(tmp_path)
    store = InMemoryCorpusStore()
    await sync_synthetic(store, tmp_path / "blobs", text, base)
    (old,) = [r for r in await store.list_versions() if r.manifest_key.startswith("syn-guideline")]
    old_provisions = await store.provisions(old.id)

    html = base / "tests/fixtures/synthetic_regulator/guideline_draft.html"
    changed = html.read_bytes().replace(b"live video session", b"live video call")
    html.write_bytes(changed)
    text = text.replace(old.sha256 or "", hashlib.sha256(changed).hexdigest())

    report = await sync_synthetic(store, tmp_path / "blobs", text, base)
    assert _outcomes(report)["syn-guideline-onboarding@2026-draft"] is Out.CREATED
    rows = [r for r in await store.list_versions() if r.manifest_key.startswith("syn-guideline")]
    assert len(rows) == 2  # the old row is still there, unchanged
    assert await store.provisions(old.id) == old_provisions
    (current,) = [r for r in current_versions(rows)]
    assert current.id != old.id and current.sha256 == hashlib.sha256(changed).hexdigest()
    para2a = next(p for p in await store.provisions(current.id) if p.path == "para.2 > (a)")
    assert "live video call" in para2a.text


async def test_reverting_the_pin_makes_the_earlier_file_current_again(tmp_path: Path) -> None:
    """Review finding B1: the newest *created* row stayed current after the pin was reverted,
    and the revert's metadata went to a row nothing reads."""
    base, text = _copy_corpus(tmp_path)
    store = InMemoryCorpusStore()
    await sync_synthetic(store, tmp_path / "blobs", text, base)
    (old,) = [r for r in await store.list_versions() if r.manifest_key.startswith("syn-guideline")]
    html = base / "tests/fixtures/synthetic_regulator/guideline_draft.html"
    changed = html.read_bytes().replace(b"live video session", b"live video call")
    html.write_bytes(changed)
    changed_text = text.replace(old.sha256 or "", hashlib.sha256(changed).hexdigest())
    await sync_synthetic(store, tmp_path / "blobs", changed_text, base)

    # Revert the pin (the original bytes are still in blob storage) and edit metadata too.
    reverted = text.replace('"synthetic test data"', '"synthetic test data (edited)"')
    report = await sync_synthetic(store, tmp_path / "blobs", reverted, base)
    key = "syn-guideline-onboarding@2026-draft"
    assert _outcomes(report)[key] is Out.REACTIVATED
    rows = [r for r in await store.list_versions() if r.manifest_key == key]
    assert len(rows) == 2  # nothing deleted or overwritten (INV-14)
    (current,) = current_versions(rows)
    assert current.id == old.id and current.sha256 == old.sha256
    assert current.metadata.reuse_terms == "synthetic test data (edited)"

    again = await sync_synthetic(store, tmp_path / "blobs", reverted, base)
    assert _outcomes(again)[key] is Out.UNCHANGED


async def test_manifest_change_is_appended_as_metadata_not_reparsed(tmp_path: Path) -> None:
    store = InMemoryCorpusStore()
    await sync_synthetic(store, tmp_path / "blobs")
    (act,) = await store.list_versions("syn-act")
    edited = MANIFEST.read_text("utf-8").replace(
        '"synthetic test data"', '"synthetic test data (edited)"', 1
    )
    report = await sync_synthetic(store, tmp_path / "blobs", edited)
    assert _outcomes(report)["syn-act@2024"] is Out.METADATA_UPDATED
    (act_after,) = await store.list_versions("syn-act")
    assert act_after.id == act.id and act_after.created_at == act.created_at
    assert act_after.metadata.reuse_terms == "synthetic test data (edited)"
    assert act_after.metadata_recorded_at > act.metadata_recorded_at


async def test_hash_mismatch_stores_nothing(tmp_path: Path) -> None:
    base, text = _copy_corpus(tmp_path)
    notice = base / "tests/fixtures/synthetic_regulator/pdf/notice_01.pdf"
    notice.write_bytes(notice.read_bytes() + b"\n% tampered")
    store = InMemoryCorpusStore()
    report = await sync_synthetic(store, tmp_path / "blobs", text, base)
    assert _outcomes(report)["syn-notice-01@2025"] is Out.HASH_MISMATCH
    assert await store.list_versions("syn-notice-01") == []


async def test_missing_file_is_reported(tmp_path: Path) -> None:
    base, text = _copy_corpus(tmp_path)
    (base / "tests/fixtures/synthetic_regulator/pdf/kyc_v1.pdf").unlink()
    report = await sync_synthetic(InMemoryCorpusStore(), tmp_path / "blobs", text, base)
    assert _outcomes(report)["syn-kyc@2024"] is Out.MISSING_FILE


async def test_blob_storage_copy_is_used_when_the_local_file_is_gone(tmp_path: Path) -> None:
    base, text = _copy_corpus(tmp_path)
    await sync_synthetic(InMemoryCorpusStore(), tmp_path / "blobs", text, base)
    shutil.rmtree(base / "tests")
    report = await sync_synthetic(InMemoryCorpusStore(), tmp_path / "blobs", text, base)
    assert {k for k, o in _outcomes(report).items() if o is Out.CREATED} == FILE_KEYS


async def test_new_pipeline_version_re_extracts_into_new_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = InMemoryCorpusStore()
    await sync_synthetic(store, tmp_path / "blobs")
    first = {r.id for r in await store.list_versions()}
    monkeypatch.setattr(sync_module, "PIPELINE_VERSION", "test.next")
    report = await sync_synthetic(store, tmp_path / "blobs")
    assert {k for k, o in _outcomes(report).items() if o is Out.CREATED} == FILE_KEYS
    rows = await store.list_versions()
    assert first < {r.id for r in rows}  # old extractions kept
    assert {r.id for r in current_versions(rows)}.isdisjoint(
        first - {r.id for r in rows if r.sha256 is None}
    )


async def test_unverified_entries_are_stored_but_never_in_force(tmp_path: Path) -> None:
    text = MANIFEST.read_text("utf-8")
    unverified = text.replace("verified: true", "verified: false")
    store = InMemoryCorpusStore()
    await sync_synthetic(store, tmp_path / "blobs", unverified)
    versions, relations = build_catalogue(await store.list_versions())
    from datetime import date

    resolution = resolve_in_force(versions, relations, ["syn-act", "syn-kyc"], date(2026, 6, 1))
    assert resolution.in_force == ()
    assert {r.reason for r in resolution.needs_review} == {ReviewReason.UNVERIFIED}


async def test_the_real_manifest_parses_and_reports_missing_files_without_crashing(
    tmp_path: Path,
) -> None:
    """CI has no downloaded originals: every pinned file is MISSING_FILE, file-less entries are
    registered, and nothing is invented."""
    text = (REPO_ROOT / "data/corpus/manifest.yaml").read_text("utf-8")
    empty_base = tmp_path / "empty"
    empty_base.mkdir()
    report = await sync_synthetic(InMemoryCorpusStore(), tmp_path / "blobs", text, empty_base)
    assert set(_outcomes(report).values()) <= {Out.MISSING_FILE, Out.REGISTERED_WITHOUT_FILE}
    assert any("Anti-Money Laundering Act" in w for w in report.warnings)


async def test_a_corrupt_stored_copy_fails_only_its_own_item(tmp_path: Path) -> None:
    """Security review S3: one corrupt blob used to fail the whole sync job."""
    base, text = _copy_corpus(tmp_path)
    await sync_synthetic(InMemoryCorpusStore(), tmp_path / "blobs", text, base)
    (blob,) = [
        p
        for p in (tmp_path / "blobs").rglob("*")
        if p.is_file() and p.read_bytes().startswith(b"<")  # the HTML guideline
    ]
    blob.chmod(0o644)
    blob.write_bytes(b"<html>tampered</html>")
    # With the local file gone too, the item is reported missing; the others still ingest.
    (base / "tests/fixtures/synthetic_regulator/guideline_draft.html").unlink()
    report = await sync_synthetic(InMemoryCorpusStore(), tmp_path / "blobs", text, base)
    outcomes = _outcomes(report)
    assert outcomes["syn-guideline-onboarding@2026-draft"] is Out.MISSING_FILE
    assert {k for k, o in outcomes.items() if o is Out.CREATED} == FILE_KEYS - {
        "syn-guideline-onboarding@2026-draft"
    }


async def test_an_unexpected_parser_error_fails_only_its_own_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review S4: only ParseError was caught, so any other error failed the job."""
    from financial_docs_copilot.adapters.parsing.html_text import HtmlParser

    def boom(self: HtmlParser, data: bytes) -> None:
        raise RecursionError("document text must not leak")

    monkeypatch.setattr(HtmlParser, "parse", boom)
    report = await sync_synthetic(InMemoryCorpusStore(), tmp_path / "blobs")
    (item,) = [i for i in report.items if i.manifest_key == "syn-guideline-onboarding@2026-draft"]
    assert item.outcome is Out.PARSE_FAILED
    assert item.detail == "parser error (RecursionError)"
    assert _outcomes(report)["syn-act@2024"] is Out.CREATED
