"""Download the corpus manifest's official documents into blob storage (M2-AT6).

Usage:
    SOURCE_FETCH_ENABLED=true uv run python scripts/fetch_corpus.py [--only <instrument_id> ...]

Only domains in config/corpus.yaml are contacted, over https, one request every few seconds.
A file whose hash differs from the manifest's pinned sha256 is refused and not stored. For an
entry with no pinned hash, the computed hash is printed: verify the document, then pin it in the
manifest yourself. This script never edits the manifest (INV-04, ADR-007).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

import yaml

from financial_docs_copilot.adapters.fetch.http_fetcher import HttpxSourceFetcher
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.services.ingestion.fetch import (
    FetchPolicy,
    FetchStatus,
    Throttle,
    fetch_manifest,
)
from financial_docs_copilot.services.ingestion.manifest import allowed_domains, load_manifest


async def main(only: set[str] | None) -> int:
    settings = Settings()
    if not settings.source_fetch_enabled:
        print("Fetching is disabled. Set SOURCE_FETCH_ENABLED=true to download sources.")
        return 2
    config = yaml.safe_load(settings.corpus_config_path.read_text(encoding="utf-8"))
    fetch_cfg = config.get("fetch", {})
    policy = FetchPolicy(
        allowed_domains=allowed_domains(config),
        max_bytes=int(fetch_cfg.get("max_bytes", 100 * 1024 * 1024)),
        max_redirects=int(fetch_cfg.get("max_redirects", 3)),
        min_interval_seconds=float(fetch_cfg.get("min_interval_seconds", 3)),
    )
    fetcher = HttpxSourceFetcher(
        user_agent=str(fetch_cfg.get("user_agent", "RegComplyGH-corpus-fetcher/0.1")),
        timeout_seconds=float(fetch_cfg.get("timeout_seconds", 60)),
    )
    try:
        results = await fetch_manifest(
            load_manifest(settings.corpus_manifest_path),
            LocalBlobStorage(settings.storage_root),
            fetcher,
            policy,
            Throttle(policy.min_interval_seconds),
            only,
        )
    finally:
        await fetcher.aclose()
    for r in results:
        line = f"{r.status.value:18} {r.manifest_key}"
        if r.sha256:
            line += f"  sha256={r.sha256}"
        if r.detail:
            line += f"  ({r.detail})"
        print(line)
    unpinned = [r for r in results if r.status is FetchStatus.FETCHED_UNPINNED]
    if unpinned:
        print("\nUnpinned downloads: check each document, then add its sha256 to the manifest.")
    return 1 if any(r.status is FetchStatus.REFUSED for r in results) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", nargs="*", help="instrument ids to fetch")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(set(args.only) if args.only else None)))
