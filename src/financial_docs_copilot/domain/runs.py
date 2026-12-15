"""Run and approval records as stored and served (DATA_MODEL: AgentRun; INV-12, INV-13).

A run record holds IDs, status, timing and budget, not document text. The run's request (which
may contain a user's question) is stored for replay but never returned by the API.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, Field, JsonValue

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.access import Role
from financial_docs_copilot.domain.approvals import Decision, InterruptKind

RunStatus = Literal["running", "awaiting_human", "completed", "abstained", "escalated", "failed"]
ApprovalStatus = Literal["pending", "decided"]

TERMINAL_RUN_STATUSES: frozenset[str] = frozenset({"completed", "abstained", "escalated", "failed"})


class RunRecord(DomainModel):
    run_id: str
    tenant_id: str
    task_type: str
    principal_id: str
    principal_role: Role
    status: RunStatus
    graph_version: str
    as_of: date
    request: dict[str, JsonValue]
    idempotency_key: str | None = None
    request_hash: str | None = None
    budget: dict[str, JsonValue] = Field(default_factory=dict)
    started_at: AwareDatetime
    updated_at: AwareDatetime
    ended_at: AwareDatetime | None = None


class ApprovalRequest(DomainModel):
    approval_id: str
    run_id: str
    tenant_id: str
    interrupt: InterruptKind
    required_role: Role
    item_ids: list[str] = Field(default_factory=list)
    items_needing_review: list[str] = Field(default_factory=list)
    status: ApprovalStatus = "pending"
    decision: Decision | None = None
    decided_by: str | None = None
    reason: str | None = None
    created_at: AwareDatetime
    decided_at: AwareDatetime | None = None
    # The full decision as the paused graph receives it (approver, reason, edits). Stored so a
    # decision recorded just before a crash is still applied on restart. Never returned by the API.
    resume: dict[str, JsonValue] | None = None
