"""Corpora the retrieval suite runs on, built in memory through the real ingestion pipeline.

* `synthetic_regulator`: the committed synthetic regulator (CI uses only this, INV-02).
* `gh_public`: the real Ghanaian corpus from `data/corpus/manifest.yaml`. The originals are
  git-ignored, so it's skipped (and reported as skipped) when they aren't downloaded.

**Evaluation assumption for `gh_public`.** Every real manifest entry is `verified: false`
until the owner checks it, and most state no commencement day, so the app rightly treats none
of them as in force (ADR-007), and real-corpus retrieval would return nothing. To measure
retrieval anyway, the harness makes an in-memory copy of the manifest where every entry is
treated as verified, and each non-draft version without a stated commencement day as in force
from 1900-01-01. The statuses and relations stated in the manifest (revoked, superseded) still
apply. The manifest file is never edited, the app never sees the copy, and every report states
the assumption. No real-corpus number says which text is law.
"""

from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.bootstrap import build_parsers
from financial_docs_copilot.core.clock import SystemClock
from financial_docs_copilot.domain.corpus import SyncOutcome, current_versions
from financial_docs_copilot.services.ingestion.manifest import parse_manifest
from financial_docs_copilot.services.ingestion.sync import CorpusSync

ASSUMED_COMMENCEMENT = date(1900, 1, 1)
GH_PUBLIC_ASSUMPTION = (
    "Manifest unverified (ADR-007). For measurement only, every entry is treated as verified "
    "and each non-draft version without a stated commencement day as in force from "
    f"{ASSUMED_COMMENCEMENT.isoformat()}; stated statuses and relations still apply. "
    "No real-corpus number says which text is law."
)

MANIFESTS = {
    "synthetic_regulator": Path("tests/fixtures/synthetic_regulator/manifest.yaml"),
    "gh_public": Path("data/corpus/manifest.yaml"),
}


@dataclass
class EvalCorpus:
    name: str
    store: InMemoryCorpusStore
    manifest_sha256: str  # of the file as committed (not of the in-memory copy)
    pipeline_versions: tuple[str, ...]
    assumption: str | None
    keys: dict[str, str] = field(default_factory=dict)  # version_id -> manifest key
    paths: dict[str, str] = field(default_factory=dict)  # provision_id -> path
    version_of: dict[str, str] = field(default_factory=dict)  # provision_id -> version_id

    def provision_key(self, provision_id: str) -> str:
        """`INSTRUMENT@version#path`, the form gold references use."""
        return f"{self.keys[self.version_of[provision_id]]}#{self.paths[provision_id]}"


FAILED_OUTCOMES = frozenset(
    {SyncOutcome.MISSING_FILE, SyncOutcome.HASH_MISMATCH, SyncOutcome.PARSE_FAILED}
)


class CorpusBuildError(RuntimeError):
    """A corpus didn't ingest cleanly. Scoring it would publish zeros as if they were results
    (rag-eval review M3), so the run stops instead."""


@dataclass(frozen=True)
class Skipped:
    name: str
    reason: str


def assume_verified(text: str) -> str:
    """The in-memory manifest copy described in the module docstring."""
    data: dict[str, Any] = yaml.safe_load(text)
    for instrument in data.get("instruments", []):
        for version in instrument.get("versions", []):
            version["verified"] = True
            if version.get("effective_from") is None and version.get("status") != "draft":
                version["effective_from"] = ASSUMED_COMMENCEMENT
    return str(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def _missing_files(text: str, root: Path) -> list[str]:
    data: dict[str, Any] = yaml.safe_load(text)
    return [
        str(v["local_path"])
        for i in data.get("instruments", [])
        for v in i.get("versions", [])
        if v.get("local_path") and v.get("sha256") and not (root / v["local_path"]).exists()
    ]


async def build_corpus(name: str, root: Path) -> EvalCorpus | Skipped:
    path = root / MANIFESTS[name]
    text = path.read_text(encoding="utf-8")
    sha = hashlib.sha256(text.encode()).hexdigest()
    assumption = None
    if name == "gh_public":
        missing = _missing_files(text, root)
        if missing:
            return Skipped(name, f"{len(missing)} original file(s) not downloaded (git-ignored)")
        text = assume_verified(text)
        assumption = GH_PUBLIC_ASSUMPTION
    store = InMemoryCorpusStore()
    with tempfile.TemporaryDirectory(prefix="eval-blobs-") as blobs:
        sync = CorpusSync(
            store, LocalBlobStorage(Path(blobs)), build_parsers(), SystemClock(), root
        )
        report = await sync.run(parse_manifest(text), sha)
    corpus = EvalCorpus(
        name=name, store=store, manifest_sha256=sha, pipeline_versions=(), assumption=assumption
    )
    versions = current_versions(await store.list_versions())
    pipelines: set[str] = set()
    for record in versions:
        corpus.keys[record.id] = record.manifest_key
        if record.parser_name:
            pipelines.add(f"{record.parser_name} {record.parser_version or ''}".strip())
        for p in await store.provisions(record.id):
            corpus.paths[p.id] = p.path
            corpus.version_of[p.id] = record.id
    corpus.pipeline_versions = tuple(sorted(pipelines))
    failed = [
        f"{i.manifest_key}: {i.outcome.value}" for i in report.items if i.outcome in FAILED_OUTCOMES
    ]
    with_provisions = set(corpus.version_of.values())
    empty = [r.manifest_key for r in versions if r.sha256 and r.id not in with_provisions]
    if failed or empty:
        details = failed + [f"{k}: no provisions" for k in empty]
        msg = f"{name} did not ingest cleanly: " + "; ".join(details)
        raise CorpusBuildError(msg)
    return corpus
