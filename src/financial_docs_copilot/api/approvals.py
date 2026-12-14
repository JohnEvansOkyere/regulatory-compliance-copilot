"""Approvals API (INV-11): list pending approvals; decide one, which resumes the paused run.

Deciding needs compliance_officer or above (checked here, 403). The runner then re-checks the
decision against the run (tenant, segregation of duties, reasons, valid edits) and audits any
refusal. A decided approval can't be decided again (409).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from financial_docs_copilot.agents.runner import (
    ApprovalNotFound,
    ApprovalNotPending,
    ApprovalRefused,
    Runner,
)
from financial_docs_copilot.api.deps import get_runner
from financial_docs_copilot.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from financial_docs_copilot.core.security import Principal, Role, require_role
from financial_docs_copilot.domain.approvals import ApprovalEdit, Decision

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])

Analyst = Annotated[Principal, Depends(require_role(Role.ANALYST))]
Officer = Annotated[Principal, Depends(require_role(Role.COMPLIANCE_OFFICER))]
RunnerDep = Annotated[Runner, Depends(get_runner)]

_FORBIDDEN_REFUSALS = {"insufficient_role", "wrong_tenant", "segregation_of_duties"}


class ApprovalOut(BaseModel):
    model_config = ConfigDict(frozen=True)
    approval_id: str
    run_id: str
    interrupt: str
    required_role: str
    status: str
    item_ids: list[str]
    items_needing_review: list[str]
    decision: str | None
    decided_by: str | None
    created_at: datetime
    decided_at: datetime | None


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Decision
    reason: str | None = Field(default=None, max_length=2000)
    edits: list[ApprovalEdit] = Field(default_factory=list, max_length=200)


class DecisionAccepted(BaseModel):
    approval_id: str
    run_id: str
    status: str


@router.get("", response_model=list[ApprovalOut])
async def list_approvals(
    principal: Analyst,
    runner: RunnerDep,
    status: Annotated[Literal["pending", "decided"] | None, Query()] = None,
) -> list[ApprovalOut]:
    found = await runner.approvals(principal, status)
    return [ApprovalOut.model_validate(a, from_attributes=True) for a in found]


@router.post("/{approval_id}", status_code=202, response_model=DecisionAccepted)
async def decide(
    approval_id: str, body: DecisionBody, principal: Officer, runner: RunnerDep
) -> DecisionAccepted:
    try:
        run = await runner.decide(
            principal,
            approval_id,
            decision=body.decision,
            reason=body.reason,
            edits=body.edits,
        )
    except ApprovalNotFound:
        raise NotFound() from None
    except ApprovalNotPending:
        raise Conflict("This approval has already been decided.") from None
    except ApprovalRefused as refused:
        if refused.reason in _FORBIDDEN_REFUSALS:
            raise Forbidden(details={"reason": refused.reason}) from None
        raise ValidationFailed(
            "The decision is not valid for this approval.", details={"reason": refused.reason}
        ) from None
    return DecisionAccepted(approval_id=approval_id, run_id=run.run_id, status=run.status)
