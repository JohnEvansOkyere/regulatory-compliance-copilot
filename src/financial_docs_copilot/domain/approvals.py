"""Results of human-in-the-loop interrupts (INV-11, AGENTIC_DESIGN §6)."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.access import Role

InterruptKind = Literal[
    "review_obligations", "review_findings", "approve_tasks", "approve_publication"
]
Decision = Literal["approve", "reject", "edit"]


class ApprovalEdit(DomainModel):
    item_id: str
    field: str
    value: str


class ApprovalRecord(DomainModel):
    approval_id: str
    interrupt: InterruptKind
    decision: Decision
    approver_id: str
    approver_role: Role
    reason: str | None = None
    edits: list[ApprovalEdit] = Field(default_factory=list)
    decided_at: AwareDatetime
