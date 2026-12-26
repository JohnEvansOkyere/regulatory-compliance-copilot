"""Fetching official sources: allow-listed hosts, https only, pinned hashes, polite (M2-AT6).

Every hop (including each redirect) is checked against the allow-list before the request is
made. A hash mismatch refuses the download and stores nothing. When no hash is pinned yet, the
computed hash is *reported* for the owner to pin in the manifest; the manifest is never edited
by code (INV-04, ADR-007).
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urljoin, urlsplit

from financial_docs_copilot.ports.blob_storage import BlobStorage
from financial_docs_copilot.ports.fetcher import FetchTransportError, SourceFetcher
from financial_docs_copilot.services.ingestion.manifest import Manifest, manifest_key


class RefusalReason(StrEnum):
    NOT_HTTPS = "not_https"
    DOMAIN_NOT_ALLOWED = "domain_not_allowed"
    TOO_MANY_REDIRECTS = "too_many_redirects"
    HTTP_ERROR = "http_error"
    TRANSPORT_ERROR = "transport_error"
    HASH_MISMATCH = "hash_mismatch"
    EMPTY_BODY = "empty_body"


class FetchRefused(Exception):
    def __init__(self, reason: RefusalReason, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class FetchPolicy:
    allowed_domains: frozenset[str]
    max_bytes: int = 100 * 1024 * 1024
    max_redirects: int = 3
    min_interval_seconds: float = 3.0


@dataclass(frozen=True)
class FetchedDocument:
    requested_url: str
    final_url: str
    data: bytes
    sha256: str
    content_type: str | None


class Throttle:
    """At most one request per `min_interval` seconds (clock and sleep injectable for tests)."""

    def __init__(
        self,
        min_interval: float,
        *,
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._interval = min_interval
        self._now = now
        self._sleep = sleep
        self._last: float | None = None

    async def wait(self) -> None:
        if self._last is not None:
            remaining = self._interval - (self._now() - self._last)
            if remaining > 0:
                await self._sleep(remaining)
        self._last = self._now()


def check_url(url: str, allowed: frozenset[str]) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise FetchRefused(RefusalReason.NOT_HTTPS, f"{parts.scheme or 'no'} scheme")
    host = (parts.hostname or "").lower()
    if host not in allowed:
        raise FetchRefused(RefusalReason.DOMAIN_NOT_ALLOWED, host or "no host")


async def fetch_document(
    url: str,
    expected_sha256: str | None,
    fetcher: SourceFetcher,
    policy: FetchPolicy,
    throttle: Throttle,
) -> FetchedDocument:
    current = url
    for _hop in range(policy.max_redirects + 1):
        check_url(current, policy.allowed_domains)
        await throttle.wait()
        try:
            response = await fetcher.get(current, policy.max_bytes)
        except FetchTransportError as exc:
            raise FetchRefused(RefusalReason.TRANSPORT_ERROR, str(exc)) from exc
        if response.status in (301, 302, 303, 307, 308) and response.location:
            current = urljoin(current, response.location)
            continue
        if response.status != 200:
            raise FetchRefused(RefusalReason.HTTP_ERROR, f"HTTP {response.status}")
        if not response.body:
            raise FetchRefused(RefusalReason.EMPTY_BODY, "empty response")
        digest = hashlib.sha256(response.body).hexdigest()
        if expected_sha256 is not None and digest != expected_sha256:
            raise FetchRefused(
                RefusalReason.HASH_MISMATCH,
                f"expected {expected_sha256[:12]}…, got {digest[:12]}…",
            )
        return FetchedDocument(url, current, response.body, digest, response.content_type)
    raise FetchRefused(RefusalReason.TOO_MANY_REDIRECTS, f"more than {policy.max_redirects}")


class FetchStatus(StrEnum):
    ALREADY_STORED = "already_stored"
    FETCHED = "fetched"  # hash matched the pinned value
    FETCHED_UNPINNED = "fetched_unpinned"  # no hash pinned: the owner must verify and pin it
    REFUSED = "refused"
    NO_SOURCE_URL = "no_source_url"


@dataclass(frozen=True)
class FetchResult:
    manifest_key: str
    status: FetchStatus
    sha256: str | None = None
    detail: str | None = None


async def fetch_manifest(
    manifest: Manifest,
    storage: BlobStorage,
    fetcher: SourceFetcher,
    policy: FetchPolicy,
    throttle: Throttle,
    only: set[str] | None = None,
) -> list[FetchResult]:
    """Download every manifest version with a `source_url` into blob storage.

    An entry whose `allowed_domain` isn't in the configured allow-list is refused even if the
    manifest names it (editing the manifest alone can't add a source)."""
    results: list[FetchResult] = []
    for inst in manifest.instruments:
        if only is not None and inst.id not in only:
            continue
        for entry in inst.versions:
            key = manifest_key(inst.id, entry.version_label)
            if entry.source_url is None:
                results.append(FetchResult(key, FetchStatus.NO_SOURCE_URL))
                continue
            if entry.allowed_domain.lower() not in policy.allowed_domains:
                results.append(
                    FetchResult(
                        key,
                        FetchStatus.REFUSED,
                        detail=f"{RefusalReason.DOMAIN_NOT_ALLOWED}: {entry.allowed_domain}",
                    )
                )
                continue
            if entry.sha256 is not None and await asyncio.to_thread(storage.exists, entry.sha256):
                results.append(FetchResult(key, FetchStatus.ALREADY_STORED, entry.sha256))
                continue
            try:
                doc = await fetch_document(
                    entry.source_url, entry.sha256, fetcher, policy, throttle
                )
            except FetchRefused as exc:
                results.append(FetchResult(key, FetchStatus.REFUSED, detail=str(exc)))
                continue
            await asyncio.to_thread(storage.put, doc.data)
            status = FetchStatus.FETCHED if entry.sha256 else FetchStatus.FETCHED_UNPINNED
            results.append(FetchResult(key, status, doc.sha256))
    return results
