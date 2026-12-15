"""Sync with the OCR fallback (ADR-015, M2-AT5/AT8 rules on a synthetic scan).

A version first read without OCR has unreadable pages. When an engine becomes available the
next sync re-reads it into a *new* row and keeps the old one (INV-14). Re-syncing with the
same engine is a no-op; a different engine version is another new row.
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from pypdf import PdfWriter

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.parsing.html_text import HtmlParser
from financial_docs_copilot.adapters.parsing.pdf_layered import LayeredPdfParser
from financial_docs_copilot.adapters.parsing.pdf_text import PdfTextLayerParser
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.domain.corpus import (
    IngestionState,
    SyncOutcome,
    SyncReport,
    TextSource,
    current_versions,
)
from financial_docs_copilot.ports.parser import OcrText
from financial_docs_copilot.services.ingestion.manifest import parse_manifest
from financial_docs_copilot.services.ingestion.sync import CorpusSync, Parsers

from ._synthetic import CLOCK

pytestmark = pytest.mark.anyio


class ScanOcr:
    name = "fake-ocr"

    def __init__(self, version: str) -> None:
        self.version = version

    def recognise(self, image: bytes) -> OcrText:
        return OcrText(text="1. A bank shall keep records.\n2. A bank shall report.", quality=0.9)


def _scan(tmp_path: Path) -> tuple[Path, str]:
    """A one-page PDF with no text layer (like a scanned Act) and a manifest pinning it."""
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    data = buf.getvalue()
    (tmp_path / "scan.pdf").write_bytes(data)
    manifest = f"""
schema_version: 1
instruments:
  - id: syn-scan
    issuer: Parliament of Examplia
    instrument_type: act
    title: "Examplia Scanned Act"
    reference_no: "Act 9100"
    jurisdiction: EX
    versions:
      - version_label: "2020"
        status: in_force
        verified: false
        effective_from: null
        source_url: null
        allowed_domain: examplia.invalid
        local_path: scan.pdf
        sha256: {hashlib.sha256(data).hexdigest()}
        text_layer: none
        reuse_terms: "synthetic test data"
"""
    return tmp_path, manifest


async def _sync(
    store: InMemoryCorpusStore, base: Path, manifest: str, ocr: ScanOcr | None
) -> SyncReport:
    pdf = LayeredPdfParser(PdfTextLayerParser(), ocr, dpi=36, workers=1)
    sync = CorpusSync(
        store,
        LocalBlobStorage(base / "blobs"),
        Parsers(pdf=pdf, html=HtmlParser(), ocr=pdf.ocr_identity),
        CLOCK,
        base,
    )
    return await sync.run(parse_manifest(manifest), "m")


async def test_scan_without_ocr_is_stored_empty_and_sent_to_review(tmp_path: Path) -> None:
    base, manifest = _scan(tmp_path)
    store = InMemoryCorpusStore()
    (item,) = (await _sync(store, base, manifest, None)).items
    assert item.outcome is SyncOutcome.CREATED
    assert item.provision_count == 0 and item.low_quality_pages == (1,)
    assert item.ingestion_state is IngestionState.NEEDS_MANUAL_REVIEW
    (again,) = (await _sync(store, base, manifest, None)).items
    assert again.outcome is SyncOutcome.UNCHANGED


async def test_ocr_becoming_available_creates_a_new_row_and_keeps_the_old(
    tmp_path: Path,
) -> None:
    base, manifest = _scan(tmp_path)
    store = InMemoryCorpusStore()
    (empty,) = (await _sync(store, base, manifest, None)).items

    (read,) = (await _sync(store, base, manifest, ScanOcr("5.5.0"))).items
    assert read.outcome is SyncOutcome.CREATED and read.version_id != empty.version_id
    assert read.provision_count == 2 and read.low_quality_pages == ()
    assert read.ingestion_state is IngestionState.PARSED

    rows = await store.list_versions()
    assert {r.id for r in rows} == {empty.version_id, read.version_id}  # old row kept
    (current,) = current_versions(rows)
    assert current.id == read.version_id
    assert current.parser_name == "pypdf-text-layer+fake-ocr"
    paths = [p.path for p in await store.provisions(read.version_id)]
    assert paths == ["s.1", "s.2"]

    (same,) = (await _sync(store, base, manifest, ScanOcr("5.5.0"))).items
    assert same.outcome is SyncOutcome.UNCHANGED and same.version_id == read.version_id


async def test_a_new_engine_version_re_reads_into_another_row(tmp_path: Path) -> None:
    base, manifest = _scan(tmp_path)
    store = InMemoryCorpusStore()
    (first,) = (await _sync(store, base, manifest, ScanOcr("5.5.0"))).items
    (second,) = (await _sync(store, base, manifest, ScanOcr("5.6.0"))).items
    assert second.outcome is SyncOutcome.CREATED and second.version_id != first.version_id
    assert len(await store.list_versions()) == 2


async def test_ocr_pages_keep_their_source_and_quality_in_the_store(tmp_path: Path) -> None:
    base, manifest = _scan(tmp_path)
    store = InMemoryCorpusStore()
    (item,) = (await _sync(store, base, manifest, ScanOcr("5.5.0"))).items
    assert item.version_id is not None
    stored = await store.get_version(item.version_id)
    assert stored is not None and stored.page_count == 1
    pages = await store.pages(item.version_id)
    assert [(p.source, p.quality) for p in pages] == [(TextSource.OCR, 0.9)]


async def test_manifest_edit_synced_without_ocr_updates_the_ocr_row(tmp_path: Path) -> None:
    """Review finding B1: a host without OCR appended metadata (e.g. a revocation) to the
    pre-OCR row, while the OCR'd row stayed current with the old metadata."""
    base, manifest = _scan(tmp_path)
    store = InMemoryCorpusStore()
    await _sync(store, base, manifest, None)
    (read,) = (await _sync(store, base, manifest, ScanOcr("5.5.0"))).items

    edited = manifest.replace('"synthetic test data"', '"synthetic test data (edited)"')
    (item,) = (await _sync(store, base, edited, None)).items
    assert item.outcome is SyncOutcome.METADATA_UPDATED and item.version_id == read.version_id
    (current,) = current_versions(await store.list_versions())
    assert current.id == read.version_id  # the better (OCR) reading stays current
    assert current.metadata.reuse_terms == "synthetic test data (edited)"
