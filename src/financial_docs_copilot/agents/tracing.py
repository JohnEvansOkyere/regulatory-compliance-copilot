"""Step traces and audit events for agent runs (INV-12, INV-15).

Everything written here is a *redacted summary*: a SHA-256 of the canonical payload, its size, and
(for objects) its top-level key names. Raw prompts, document text and model output never reach
the recorder or the logs.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, JsonValue

from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.core.ids import IdGenerator
from financial_docs_copilot.domain.runtime import (
    ActorType,
    AgentStepRecord,
    AuditEventRecord,
    NodeMode,
    RedactedPayload,
    StepKind,
    StepOutcome,
)
from financial_docs_copilot.ports.run_recorder import RunRecorder

_SAFE_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def redact_payload(value: BaseModel | JsonValue) -> RedactedPayload:
    """Hash, size and safe top-level keys of a payload. Keys that don't look like identifiers
    (they could carry injected text) are left out."""
    data: Any = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    if isinstance(data, str):
        encoded = data.encode("utf-8")
    else:
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode()
    keys = sorted(k for k in data if _SAFE_KEY.match(k)) if isinstance(data, dict) else []
    return RedactedPayload(
        sha256=hashlib.sha256(encoded).hexdigest(), size_bytes=len(encoded), keys=keys
    )


class Tracer:
    """Builds step and audit records with injected clock and IDs, and hands them to the recorder."""

    def __init__(
        self,
        recorder: RunRecorder,
        clock: Clock,
        ids: IdGenerator,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._recorder = recorder
        self._clock = clock
        self._ids = ids
        self.monotonic = monotonic

    def elapsed_ms(self, started: float) -> int:
        return max(0, round((self.monotonic() - started) * 1000))

    async def step(
        self,
        *,
        run_id: str,
        tenant_id: str,
        node: str,
        mode: NodeMode,
        kind: StepKind,
        outcome: StepOutcome,
        tool_name: str | None = None,
        input_payload: BaseModel | JsonValue = None,
        output_payload: BaseModel | JsonValue = None,
        model: str | None = None,
        prompt_version: str | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        latency_ms: int = 0,
        item_id: str | None = None,
    ) -> AgentStepRecord:
        record = AgentStepRecord(
            step_id=self._ids.new_id(),
            run_id=run_id,
            tenant_id=tenant_id,
            node=node,
            mode=mode,
            kind=kind,
            tool_name=tool_name,
            input_redacted=None if input_payload is None else redact_payload(input_payload),
            output_redacted=None if output_payload is None else redact_payload(output_payload),
            model=model,
            prompt_version=prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            outcome=outcome,
            item_id=item_id,
            created_at=self._clock.now(),
        )
        await self._recorder.record_step(record)
        return record

    async def audit(
        self,
        *,
        tenant_id: str,
        actor_type: ActorType,
        actor_id: str,
        event_type: str,
        entity_type: str,
        entity_id: str,
        run_id: str | None = None,
        correlation_id: str | None = None,
        payload: dict[str, JsonValue] | None = None,
    ) -> AuditEventRecord:
        event = AuditEventRecord(
            event_id=self._ids.new_id(),
            tenant_id=tenant_id,
            actor_type=actor_type,
            actor_id=actor_id,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            run_id=run_id,
            correlation_id=correlation_id,
            payload_redacted=payload or {},
            created_at=self._clock.now(),
        )
        await self._recorder.record_audit(event)
        return event
