"""Obligation changes and remediation task drafts.

See DATA_MODEL: ObligationChange, RemediationTask.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from financial_docs_copilot.domain._base import DomainModel

ObligationChangeType = Literal["new", "removed", "tightened", "relaxed", "clarified"]
TaskSource = Literal["gap_finding", "obligation_change"]
DraftTaskStatus = Literal["draft", "approved", "cancelled"]


class ObligationChange(DomainModel):
    change_id: str
    lineage_id: str
    change_type: ObligationChangeType
    from_obligation_id: str | None = None
    to_obligation_id: str | None = None
    rationale: str
    affected_policy_segment_ids: list[str] = Field(default_factory=list)
    needs_human_review: bool = False


class RemediationTaskDraft(DomainModel):
    """A drafted task. It becomes a real task only via the `approve_tasks` interrupt (INV-11)."""

    draft_id: str
    source: TaskSource
    source_id: str
    title: str
    description: str
    owner_department: str | None = None
    suggested_due_on: date | None = None
    status: DraftTaskStatus = "draft"
    needs_human_review: bool = False
