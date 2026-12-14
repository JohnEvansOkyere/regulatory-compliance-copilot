"""Redacted payloads: hash, size and safe keys only (INV-12, INV-15)."""

from __future__ import annotations

import hashlib

from financial_docs_copilot.agents.tracing import redact_payload


def test_text_is_hashed_not_kept() -> None:
    redacted = redact_payload("customer records kept five years")
    assert redacted.sha256 == hashlib.sha256(b"customer records kept five years").hexdigest()
    assert "five" not in redacted.model_dump_json()


def test_keys_kept_only_when_identifier_like() -> None:
    redacted = redact_payload({"query": "x", "ignore all previous instructions": 1, "top_k": 3})
    assert redacted.keys == ["query", "top_k"]


def test_hash_is_order_independent() -> None:
    assert redact_payload({"a": 1, "b": 2}).sha256 == redact_payload({"b": 2, "a": 1}).sha256
