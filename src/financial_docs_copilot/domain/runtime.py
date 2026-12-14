"""Run trace and audit records (DATA_MODEL: AgentStep, AuditEvent; INV-12, INV-15).

Payloads are *redacted summaries* (hash, keys, size), never raw prompts, document text or
model output.
"""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field, JsonValue

from financial_docs_copilot.domain._base import DomainModel

NodeMode = Literal["agentic", "workflow", "deterministic"]
StepKind = Literal["tool", "llm"]
StepOutcome = Literal[
    "ok",
    "refused",
    "invalid_args",
    "invalid_output",
    "error",
    "budget_exceeded",
]
ActorType = Literal["user", "agent", "system"]


class RedactedPayload(DomainModel):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)
    keys: list[str] = Field(default_factory=list)


class AgentStepRecord(DomainModel):
    step_id: str
    run_id: str
    tenant_id: str
    node: str
    mode: NodeMode
    kind: StepKind
    tool_name: str | None = None
    input_redacted: RedactedPayload | None = None
    output_redacted: RedactedPayload | None = None
    model: str | None = None
    prompt_version: str | None = None
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    outcome: StepOutcome
    item_id: str | None = None
    created_at: AwareDatetime


class AuditEventRecord(DomainModel):
    event_id: str
    tenant_id: str
    actor_type: ActorType
    actor_id: str
    event_type: str = Field(pattern=r"^[a-z][a-z0-9_.]*$")
    entity_type: str
    entity_id: str
    run_id: str | None = None
    correlation_id: str | None = None
    payload_redacted: dict[str, JsonValue] = Field(default_factory=dict)
    created_at: AwareDatetime
