"""Correlation-ID middleware (M0-AT2).

Reads `X-Correlation-ID` or creates one, binds it to the log context, stores it on the request
state, and echoes it on the response. It is written as plain ASGI middleware because Starlette's
500 handler runs *outside* user middleware. That handler reads the ID from `request.state` and sets
the header itself, so crashes carry the ID too.
"""

from __future__ import annotations

import re

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from financial_docs_copilot.core.ids import IdGenerator

CORRELATION_HEADER = "X-Correlation-ID"
STATE_KEY = "correlation_id"

# Incoming IDs end up in logs and response headers. Accept only short, plain tokens so a client
# can't inject fake log lines or oversized headers. Anything else is replaced, not rejected.
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def is_safe_correlation_id(value: str | None) -> bool:
    return value is not None and _SAFE_ID.fullmatch(value) is not None


def correlation_id_from(conn: HTTPConnection) -> str | None:
    """The correlation ID the middleware assigned to this request, if it ran."""
    value = conn.scope.get("state", {}).get(STATE_KEY)
    return value if isinstance(value, str) else None


class CorrelationIdMiddleware:
    def __init__(self, app: ASGIApp, id_generator: IdGenerator) -> None:
        self.app = app
        self.id_generator = id_generator

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get(CORRELATION_HEADER)
        correlation_id = incoming if is_safe_correlation_id(incoming) else None
        if correlation_id is None:
            correlation_id = self.id_generator.new_id()
        scope.setdefault("state", {})[STATE_KEY] = correlation_id

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[CORRELATION_HEADER] = correlation_id
            await send(message)

        with structlog.contextvars.bound_contextvars(correlation_id=correlation_id):
            await self.app(scope, receive, send_with_header)
