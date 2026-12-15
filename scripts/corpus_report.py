"""Ingest the real corpus and write the ingestion report (M2-AT7, AT8).

Usage:
    uv run python scripts/corpus_report.py [--manifest data/corpus/manifest.yaml]
        [--as-of YYYY-MM-DD] [--out evals/reports/m2_real_corpus.md]

Reads the downloaded originals (git-ignored, see data/corpus/files/) through the same parsers
as the app, including the OCR fallback when Tesseract is installed. Everything is held in
memory and a temporary blob store: this script changes no database and never edits the
manifest (INV-04). The report holds counts and hash prefixes only, never document text.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.bootstrap import build_parsers
from financial_docs_copilot.core.clock import SystemClock
from financial_docs_copilot.domain.corpus import SyncReport
from financial_docs_copilot.services.ingestion.manifest import parse_manifest
from financial_docs_copilot.services.ingestion.report import (
    ReportRow,
    build_report,
    render_markdown,
)
from financial_docs_copilot.services.ingestion.sync import PIPELINE_VERSION, CorpusSync

REPO_ROOT = Path(__file__).resolve().parents[1]


async def ingest(text: str, as_of: date) -> tuple[list[ReportRow], SyncReport, str | None]:
    parsers = build_parsers()
    store = InMemoryCorpusStore()
    with tempfile.TemporaryDirectory(prefix="corpus-report-") as blobs:
        sync = CorpusSync(store, LocalBlobStorage(Path(blobs)), parsers, SystemClock(), REPO_ROOT)
        report = await sync.run(parse_manifest(text), hashlib.sha256(text.encode()).hexdigest())
    return await build_report(store, report, as_of), report, parsers.ocr


def main(manifest_path: Path, as_of: date, out: Path) -> int:
    text = manifest_path.read_text(encoding="utf-8")
    rows, report, ocr = asyncio.run(ingest(text, as_of))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        render_markdown(
            rows,
            manifest_sha256=report.manifest_sha256,
            pipeline_version=PIPELINE_VERSION,
            ocr=ocr,
            as_of=as_of,
            generated_on=datetime.now(UTC).date(),
            warnings=report.warnings,
        ),
        encoding="utf-8",
    )
    ingested = sum(1 for r in rows if r.provisions > 0)
    print(f"{ingested} of {len(rows)} versions have provisions; report written to {out}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--manifest", type=Path, default=REPO_ROOT / "data/corpus/manifest.yaml")
    parser.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(UTC).date())
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "evals/reports/m2_real_corpus.md")
    args = parser.parse_args()
    sys.exit(main(args.manifest, args.as_of, args.out))
