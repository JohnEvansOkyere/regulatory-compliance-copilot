"""M2-AT6: the fetcher refuses non-allow-listed domains (including via redirects), plain http,
and hash mismatches; it is rate-limited, and never stores a refused download."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest

from financial_docs_copilot.adapters.fetch.http_fetcher import HttpxSourceFetcher
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.ports.fetcher import FetchResponse, FetchTransportError
from financial_docs_copilot.services.ingestion.fetch import (
    FetchPolicy,
    FetchRefused,
    FetchStatus,
    RefusalReason,
    Throttle,
    fetch_document,
    fetch_manifest,
)
from financial_docs_copilot.services.ingestion.manifest import parse_manifest

pytestmark = pytest.mark.anyio

BODY = b"%PDF-1.7 official document"
SHA = hashlib.sha256(BODY).hexdigest()
POLICY = FetchPolicy(allowed_domains=frozenset({"www.bog.gov.gh", "fic.gov.gh"}))


class FakeFetcher:
    def __init__(self, routes: dict[str, FetchResponse]) -> None:
        self.routes = routes
        self.requested: list[str] = []

    async def get(self, url: str, max_bytes: int) -> FetchResponse:
        self.requested.append(url)
        if url not in self.routes:
            raise FetchTransportError("no route")
        return self.routes[url]


def ok(body: bytes = BODY) -> FetchResponse:
    return FetchResponse(200, body, None, "application/pdf")


def redirect(to: str) -> FetchResponse:
    return FetchResponse(302, b"", to, None)


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def throttle(time: FakeTime | None = None) -> Throttle:
    t = time or FakeTime()
    return Throttle(3.0, now=t.monotonic, sleep=t.sleep)


async def test_allowed_url_with_matching_hash_is_fetched() -> None:
    fetcher = FakeFetcher({"https://www.bog.gov.gh/a.pdf": ok()})
    doc = await fetch_document("https://www.bog.gov.gh/a.pdf", SHA, fetcher, POLICY, throttle())
    assert (doc.sha256, doc.data) == (SHA, BODY)


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("https://www.ghalii.org/act.pdf", RefusalReason.DOMAIN_NOT_ALLOWED),
        ("https://bog.gov.gh.evil.example/a.pdf", RefusalReason.DOMAIN_NOT_ALLOWED),
        ("https://user@evil.example/www.bog.gov.gh/a.pdf", RefusalReason.DOMAIN_NOT_ALLOWED),
        ("http://www.bog.gov.gh/a.pdf", RefusalReason.NOT_HTTPS),
        ("file:///etc/passwd", RefusalReason.NOT_HTTPS),
    ],
)
async def test_non_allow_listed_or_insecure_urls_are_refused_before_any_request(
    url: str, reason: RefusalReason
) -> None:
    fetcher = FakeFetcher({url: ok()})
    with pytest.raises(FetchRefused) as exc:
        await fetch_document(url, None, fetcher, POLICY, throttle())
    assert exc.value.reason is reason
    assert fetcher.requested == []


async def test_redirect_to_another_domain_is_refused() -> None:
    fetcher = FakeFetcher(
        {
            "https://www.bog.gov.gh/a.pdf": redirect("https://mirror.example/a.pdf"),
            "https://mirror.example/a.pdf": ok(),
        }
    )
    with pytest.raises(FetchRefused) as exc:
        await fetch_document("https://www.bog.gov.gh/a.pdf", SHA, fetcher, POLICY, throttle())
    assert exc.value.reason is RefusalReason.DOMAIN_NOT_ALLOWED
    assert fetcher.requested == ["https://www.bog.gov.gh/a.pdf"]


async def test_relative_redirect_on_an_allowed_domain_is_followed() -> None:
    fetcher = FakeFetcher(
        {
            "https://www.bog.gov.gh/a.pdf": redirect("/uploads/a.pdf"),
            "https://www.bog.gov.gh/uploads/a.pdf": ok(),
        }
    )
    doc = await fetch_document("https://www.bog.gov.gh/a.pdf", SHA, fetcher, POLICY, throttle())
    assert doc.final_url == "https://www.bog.gov.gh/uploads/a.pdf"


async def test_redirect_loops_are_capped() -> None:
    fetcher = FakeFetcher({"https://www.bog.gov.gh/a.pdf": redirect("/a.pdf")})
    with pytest.raises(FetchRefused) as exc:
        await fetch_document("https://www.bog.gov.gh/a.pdf", None, fetcher, POLICY, throttle())
    assert exc.value.reason is RefusalReason.TOO_MANY_REDIRECTS
    assert len(fetcher.requested) == POLICY.max_redirects + 1


async def test_hash_mismatch_is_refused() -> None:
    fetcher = FakeFetcher({"https://www.bog.gov.gh/a.pdf": ok(b"%PDF tampered")})
    with pytest.raises(FetchRefused) as exc:
        await fetch_document("https://www.bog.gov.gh/a.pdf", SHA, fetcher, POLICY, throttle())
    assert exc.value.reason is RefusalReason.HASH_MISMATCH


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (FetchResponse(404, b"", None, None), RefusalReason.HTTP_ERROR),
        (FetchResponse(200, b"", None, None), RefusalReason.EMPTY_BODY),
    ],
)
async def test_http_errors_are_refused(response: FetchResponse, reason: RefusalReason) -> None:
    fetcher = FakeFetcher({"https://www.bog.gov.gh/a.pdf": response})
    with pytest.raises(FetchRefused) as exc:
        await fetch_document("https://www.bog.gov.gh/a.pdf", None, fetcher, POLICY, throttle())
    assert exc.value.reason is reason


async def test_requests_are_spaced_out() -> None:
    time = FakeTime()
    t = throttle(time)
    fetcher = FakeFetcher({"https://www.bog.gov.gh/a.pdf": ok()})
    for _ in range(3):
        await fetch_document("https://www.bog.gov.gh/a.pdf", SHA, fetcher, POLICY, t)
    assert time.slept == [3.0, 3.0]


MANIFEST = """
schema_version: 1
instruments:
  - id: x-act
    issuer: Parliament
    instrument_type: act
    title: "X Act"
    reference_no: null
    jurisdiction: GH
    versions:
      - version_label: pinned
        status: in_force
        verified: false
        source_url: "https://www.bog.gov.gh/pinned.pdf"
        allowed_domain: www.bog.gov.gh
        sha256: {sha}
      - version_label: unpinned
        status: in_force
        verified: false
        source_url: "https://www.bog.gov.gh/unpinned.pdf"
        allowed_domain: www.bog.gov.gh
      - version_label: tampered
        status: in_force
        verified: false
        source_url: "https://www.bog.gov.gh/tampered.pdf"
        allowed_domain: www.bog.gov.gh
        sha256: {other_sha}
      - version_label: unlisted-domain
        status: in_force
        verified: false
        source_url: "https://data.gov.gh/x.pdf"
        allowed_domain: data.gov.gh
      - version_label: no-url
        status: draft
        verified: false
        source_url: null
        allowed_domain: www.bog.gov.gh
"""


async def test_fetch_manifest_stores_only_verified_downloads(tmp_path: Path) -> None:
    storage = LocalBlobStorage(tmp_path)
    fetcher = FakeFetcher(
        {
            "https://www.bog.gov.gh/pinned.pdf": ok(),
            "https://www.bog.gov.gh/unpinned.pdf": ok(b"%PDF other"),
            "https://www.bog.gov.gh/tampered.pdf": ok(b"%PDF tampered"),
            "https://data.gov.gh/x.pdf": ok(),
        }
    )
    manifest = parse_manifest(
        MANIFEST.format(sha=SHA, other_sha=hashlib.sha256(b"%PDF expected").hexdigest())
    )
    results = await fetch_manifest(manifest, storage, fetcher, POLICY, throttle())
    by_label = {r.manifest_key.split("@")[1]: r for r in results}
    assert by_label["pinned"].status is FetchStatus.FETCHED
    assert by_label["unpinned"].status is FetchStatus.FETCHED_UNPINNED
    assert by_label["unpinned"].sha256 == hashlib.sha256(b"%PDF other").hexdigest()
    assert by_label["tampered"].status is FetchStatus.REFUSED
    assert by_label["unlisted-domain"].status is FetchStatus.REFUSED
    assert by_label["no-url"].status is FetchStatus.NO_SOURCE_URL
    assert "https://data.gov.gh/x.pdf" not in fetcher.requested  # config allow-list wins
    assert not storage.exists(hashlib.sha256(b"%PDF tampered").hexdigest())
    assert storage.get(SHA) == BODY

    again = await fetch_manifest(manifest, storage, fetcher, POLICY, throttle())
    assert {r.manifest_key: r.status for r in again}["x-act@pinned"] is FetchStatus.ALREADY_STORED


async def test_httpx_adapter_does_not_follow_redirects_and_caps_size() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/moved":
            return httpx.Response(302, headers={"location": "https://evil.example/"})
        assert request.headers["user-agent"] == "test-agent"
        return httpx.Response(200, content=b"x" * 2048)

    fetcher = HttpxSourceFetcher(
        user_agent="test-agent", timeout_seconds=5, transport=httpx.MockTransport(handler)
    )
    try:
        moved = await fetcher.get("https://www.bog.gov.gh/moved", 10_000)
        assert (moved.status, moved.location) == (302, "https://evil.example/")
        with pytest.raises(FetchTransportError, match="larger"):
            await fetcher.get("https://www.bog.gov.gh/big", 1024)
    finally:
        await fetcher.aclose()
