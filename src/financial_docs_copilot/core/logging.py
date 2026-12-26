"""Structured logging with a redaction processor (INV-15).

Logs carry IDs, hashes, counts and statuses, never document text, prompts or secrets. The redaction
processor runs before rendering in both console and JSON modes, so neither format can leak.
"""

from __future__ import annotations

import hashlib
import logging
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog
from structlog.typing import Processor

from financial_docs_copilot.core.config import LogFormat, Settings

MASK = "***"
MAX_STRING_LENGTH = 200

# Keys whose values are always masked, compared case-insensitively.
SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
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
        "secret",
        "cookie",
    }
)
# Suffixes that mark a key as sensitive too, e.g. `llm_api_key`, `refresh_token`.
SENSITIVE_SUFFIXES: tuple[str, ...] = ("_api_key", "_token", "_password", "_secret")


def _is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return lowered in SENSITIVE_KEYS or lowered.endswith(SENSITIVE_SUFFIXES)


def _fingerprint(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"<redacted sha256:{digest} len={len(value)}>"


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return _fingerprint(value) if len(value) > MAX_STRING_LENGTH else value
    if isinstance(value, Mapping):
        return {k: MASK if _is_sensitive(str(k)) else _redact_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_redact_value(v) for v in value]
    return value


def redact_event(
    _logger: Any, _method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: mask sensitive keys and hash long strings, recursively."""
    for key in list(event_dict):
        if _is_sensitive(key):
            event_dict[key] = MASK
        else:
            event_dict[key] = _redact_value(event_dict[key])
    return event_dict


def configure_logging(settings: Settings) -> None:
    """Configure structlog for the process. Safe to call more than once (tests do)."""
    # These libraries can log whole requests, and their logs skip the redaction below. The SDK
    # would otherwise obey ANTHROPIC_LOG=debug.
    for vendor in ("anthropic", "httpx", "httpcore"):
        logging.getLogger(vendor).setLevel(logging.WARNING)
    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_format is LogFormat.JSON
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_event,
        renderer,
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[settings.log_level.value]
        ),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )
