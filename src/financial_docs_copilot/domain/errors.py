"""Errors that are safe to keep in run state and show to users (INV-15).

A `SafeError` carries a stable code and a short generic message. It never holds document text,
stack traces, or raw LLM output.
"""

from __future__ import annotations

from pydantic import Field

from financial_docs_copilot.domain._base import DomainModel


class SafeError(DomainModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    message: str = Field(max_length=200)
    node: str | None = None
    item_id: str | None = None
    retryable: bool = False
