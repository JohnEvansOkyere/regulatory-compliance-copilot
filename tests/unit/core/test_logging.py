"""M0-AT4: the redaction processor masks secrets, policy text, prompts and long strings (INV-15)."""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
import structlog

from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.core.logging import (
    MASK,
    configure_logging,
    redact_event,
)


def test_m0_at4_captured_log_event_is_redacted(
    capsys: pytest.CaptureFixture[str], settings_factory: Callable[..., Settings]
) -> None:
    configure_logging(settings_factory(LOG_FORMAT="json"))
    long_text = "Section 12(3)(b) requires " + "a" * 400

    structlog.get_logger("test").info(
        "llm_call",
        api_key="sk-live-123",
        policy_text="Our KYC policy says...",
        prompt="You are a compliance assistant",
        note=long_text,
        tokens_in=42,
    )

    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    event = json.loads(lines[-1])
    assert event["event"] == "llm_call"
    assert event["api_key"] == MASK
    assert event["policy_text"] == MASK
    assert event["prompt"] == MASK
    assert event["note"].startswith("<redacted sha256:")
    assert "len=" in event["note"]
    assert event["tokens_in"] == 42
    raw = lines[-1]
    for secret in ("sk-live-123", "Our KYC policy", "compliance assistant", "Section 12"):
        assert secret not in raw


@pytest.mark.parametrize(
    "key",
    [
        "text",
        "content",
        "quote",
        "policy_text",
        "prompt",
        "completion",
        "password",
        "token",
        "api_key",
        "authorization",
        "Authorization",
        "LLM_API_KEY",
        "refresh_token",
    ],
)
def test_sensitive_keys_are_masked(key: str) -> None:
    out = redact_event(None, "info", {"event": "x", key: "value"})

    assert out[key] == MASK


def test_nested_structures_are_redacted() -> None:
    out = redact_event(
        None,
        "info",
        {
            "event": "x",
            "headers": {"authorization": "Bearer abc", "accept": "json"},
            "chunks": [{"chunk_id": "c1", "text": "secret clause"}],
        },
    )

    assert out["headers"] == {"authorization": MASK, "accept": "json"}
    assert out["chunks"] == [{"chunk_id": "c1", "text": MASK}]


def test_strings_at_limit_are_kept_and_hash_is_stable() -> None:
    at_limit = "b" * 200
    over = "b" * 201

    first = redact_event(None, "info", {"event": "x", "a": at_limit, "b": over})
    second = redact_event(None, "info", {"event": "x", "b": over})

    assert first["a"] == at_limit
    assert first["b"] != over
    assert first["b"] == second["b"]
    assert "len=201" in first["b"]


def test_console_format_also_redacts(
    capsys: pytest.CaptureFixture[str], settings_factory: Callable[..., Settings]
) -> None:
    configure_logging(settings_factory(LOG_FORMAT="console"))

    structlog.get_logger("test").info("x", password="hunter2")

    assert "hunter2" not in capsys.readouterr().out
