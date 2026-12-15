"""`SourceFetcher` over httpx: one request per call, no automatic redirects, size-capped.

Redirects are returned to the caller, which checks the new host against the allow-list before
following (INV-02). The body is streamed and abandoned once it exceeds `max_bytes`.
"""

from __future__ import annotations

import httpx

from financial_docs_copilot.ports.fetcher import FetchResponse, FetchTransportError


class HttpxSourceFetcher:
    def __init__(
        self,
        *,
        user_agent: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            follow_redirects=False,
            timeout=timeout_seconds,
            headers={"User-Agent": user_agent},
            transport=transport,
        )

    async def get(self, url: str, max_bytes: int) -> FetchResponse:
        try:
            async with self._client.stream("GET", url) as response:
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        msg = f"response larger than {max_bytes} bytes"
                        raise FetchTransportError(msg)
                    chunks.append(chunk)
                return FetchResponse(
                    status=response.status_code,
                    body=b"".join(chunks),
                    location=response.headers.get("location"),
                    content_type=response.headers.get("content-type"),
                )
        except httpx.HTTPError as exc:
            msg = f"network error: {type(exc).__name__}"
            raise FetchTransportError(msg) from exc

    async def aclose(self) -> None:
        await self._client.aclose()
