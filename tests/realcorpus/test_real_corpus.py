"""M2-AT7 and M2-AT8 on the real corpus (`make test-realcorpus`).

Needs the downloaded originals in data/corpus/files/ (git-ignored, pinned by sha256 in the
manifest). Without them every test here skips, with the reason. The OCR test also needs
Tesseract; without it, it skips rather than passing on the empty scan.

These tests check that ingestion runs and reports honestly. They don't measure tree accuracy:
the real corpus has no gold labels yet (INV-17).
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import yaml

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.bootstrap import build_parsers
from financial_docs_copilot.core.clock import FixedClock
from financial_docs_copilot.domain.corpus import (
    IngestionState,
    TextSource,
    build_catalogue,
    current_versions,
)
from financial_docs_copilot.domain.versioning import ReviewReason, resolve_in_force
from financial_docs_copilot.services.ingestion.manifest import parse_manifest
from financial_docs_copilot.services.ingestion.report import (
    ReportRow,
    build_report,
    render_markdown,
)
from financial_docs_copilot.services.ingestion.sync import PIPELINE_VERSION, CorpusSync

pytestmark = pytest.mark.realcorpus

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = REPO_ROOT / "data" / "corpus" / "manifest.yaml"
AS_OF = date(2026, 12, 15)
ACT_1044 = "gh-act-1044@2020"


def _local_files(manifest: dict[str, object]) -> list[Path]:
    instruments = manifest["instruments"]
    assert isinstance(instruments, list)
    return [
        REPO_ROOT / v["local_path"]
        for i in instruments
        for v in i["versions"]
        if v.get("local_path")
    ]


@pytest.fixture(scope="module")
def ingested(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[InMemoryCorpusStore, list[ReportRow], str, str | None]:
    text = MANIFEST.read_text("utf-8")
    missing = [p for p in _local_files(yaml.safe_load(text)) if not p.is_file()]
    if missing:
        pytest.skip(f"{len(missing)} real corpus file(s) not downloaded (scripts/fetch_corpus.py)")
    parsers = build_parsers()
    store = InMemoryCorpusStore()
    sync = CorpusSync(
        store,
        LocalBlobStorage(tmp_path_factory.mktemp("blobs")),
        parsers,
        FixedClock(datetime(2026, 12, 15, tzinfo=UTC)),
        REPO_ROOT,
    )

    async def run() -> tuple[list[ReportRow], str]:
        report = await sync.run(parse_manifest(text), hashlib.sha256(text.encode()).hexdigest())
        rows = await build_report(store, report, AS_OF)
        markdown = render_markdown(
            rows,
            manifest_sha256=report.manifest_sha256,
            pipeline_version=PIPELINE_VERSION,
            ocr=parsers.ocr,
            as_of=AS_OF,
            generated_on=AS_OF,
            warnings=report.warnings,
        )
        return rows, markdown

    rows, markdown = asyncio.run(run())
    return store, rows, markdown, parsers.ocr


def test_at7_at_least_five_real_instruments_ingest(ingested) -> None:  # type: ignore[no-untyped-def]
    _, rows, _, _ = ingested
    with_provisions = {r.manifest_key.split("@")[0] for r in rows if r.provisions > 0}
    assert len(with_provisions) >= 5, with_provisions


def test_at7_report_lists_counts_for_every_manifest_version(ingested) -> None:  # type: ignore[no-untyped-def]
    _, rows, markdown, _ = ingested
    manifest = parse_manifest(MANIFEST.read_text("utf-8"))
    keys = {f"{i.id}@{v.version_label}" for i in manifest.instruments for v in i.versions}
    assert {r.manifest_key for r in rows} == keys
    for key in keys:
        assert f"`{key}`" in markdown
    assert "Refs (unresolved)" in markdown and "Flagged chars" in markdown


def test_at7_report_contains_no_document_text(ingested) -> None:  # type: ignore[no-untyped-def]
    store, rows, markdown, _ = ingested
    row = next(r for r in rows if r.manifest_key == "gh-act-930@2016")

    async def sample() -> list[str]:
        records = current_versions(await store.list_versions("gh-act-930"))
        provisions = await store.provisions(records[0].id)
        return [p.text for p in provisions if len(p.text) > 60][:50]

    assert row.provisions > 0
    for text in asyncio.run(sample()):
        assert text[:60] not in markdown  # INV-15: counts only


def test_at7_unverified_entries_are_never_in_force(ingested) -> None:  # type: ignore[no-untyped-def]
    _, rows, _, _ = ingested
    assert not [r for r in rows if r.in_force_status == "in_force"]


def test_at8_scan_without_ocr_is_reported_not_guessed(ingested) -> None:  # type: ignore[no-untyped-def]
    _, rows, _, ocr = ingested
    if ocr is not None:
        pytest.skip("OCR is installed; see the OCR test")
    row = next(r for r in rows if r.manifest_key == ACT_1044)
    assert row.ingestion_state == IngestionState.NEEDS_MANUAL_REVIEW.value
    assert row.provisions == 0 and len(row.low_quality_pages) == row.pages == 60


def test_at8_act_1044_is_ingested_through_ocr_with_page_quality(ingested) -> None:  # type: ignore[no-untyped-def]
    store, rows, _, ocr = ingested
    if ocr is None:
        pytest.skip("tesseract with 'eng' data not installed (sudo apt install tesseract-ocr)")
    row = next(r for r in rows if r.manifest_key == ACT_1044)
    assert row.parser is not None and "tesseract" in row.parser

    async def pages() -> list[tuple[TextSource, float | None]]:
        (record,) = current_versions(await store.list_versions("gh-act-1044"))
        return [(p.source, p.quality) for p in await store.pages(record.id)]

    recorded = asyncio.run(pages())
    assert len(recorded) == 60
    assert all(source is TextSource.OCR for source, _ in recorded)
    assert all(quality is not None and 0.0 <= quality <= 1.0 for _, quality in recorded)
    assert row.provisions > 0


def test_at8_undated_versions_need_review_even_when_verified(ingested) -> None:  # type: ignore[no-untyped-def]
    """Flip `verified` in memory only (the manifest file is never edited): versions with
    `effective_from: null` must still go to review, never silently in force (INV-06)."""
    store, _, _, _ = ingested

    async def resolve() -> tuple[set[str], set[str], dict[str, ReviewReason]]:
        records = current_versions(await store.list_versions())
        verified = [
            r.model_copy(update={"metadata": r.metadata.model_copy(update={"verified": True})})
            for r in records
        ]
        versions, relations = build_catalogue(verified)
        result = resolve_in_force(versions, relations, {r.instrument_id for r in records}, AS_OF)
        undated = {r.id for r in verified if r.metadata.effective_from is None}
        reasons = {i.version_id: i.reason for i in result.needs_review}
        return undated, set(result.version_ids()), reasons

    undated, in_force, reasons = asyncio.run(resolve())
    assert undated, "the real manifest has versions without a stated effective day"
    assert not undated & in_force
    assert {reasons.get(v) for v in undated} == {ReviewReason.EFFECTIVE_DATE_UNKNOWN}
