"""Fetching official source documents over HTTP (INV-02). Allow-listing and hash checks are the
service's job (`services.ingestion.fetch`); the adapter only transfers bytes, one hop at a time,
so every redirect target is checked before it is followed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class FetchResponse:
    status: int
    body: bytes
    location: str | None  # redirect target, if any
    content_type: str | None


class FetchTransportError(Exception):
    pass


class SourceFetcher(Protocol):
    async def get(self, url: str, max_bytes: int) -> FetchResponse:
        """One GET, no automatic redirects. Raises FetchTransportError on network errors or a
        body larger than `max_bytes`."""
        ...
