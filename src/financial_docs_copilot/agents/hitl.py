"""Human-in-the-loop interrupts (INV-01, INV-11, AGENTIC_DESIGN §6).

Each gate node runs twice:
1. it sets `status="awaiting_human"` (so the paused checkpoint says so) and loops to itself;
2. it calls LangGraph's `interrupt(payload)`, and the run pauses until resumed with a decision.

`check_resume` validates a decision: the right approval, the approver's tenant and role
(compliance_officer or above), segregation of duties (the run's initiator can't approve it), and
well-formed edits. The API calls it *before* resuming, to answer 403/422 and audit the refusal.
The gate calls it again as defence in depth. An invalid decision never takes effect: the gate
interrupts again. Nothing before `interrupt()` has side effects, because a node re-runs from its
start on resume (M1-AT7: no duplicated steps).

Payloads carry IDs and counts only, never document text (INV-15).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Literal

from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import NodeCallable
from financial_docs_copilot.agents.state import CaseState
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.domain.approvals import (
    ApprovalEdit,
    ApprovalRecord,
    Decision,
    InterruptKind,
)

REQUIRED_ROLE = Role.COMPLIANCE_OFFICER

ResumeRefusal = Literal[
    "wrong_approval",
    "wrong_tenant",
    "insufficient_role",
    "segregation_of_duties",
    "reason_required",
    "invalid_edit",
    "decision_not_supported",
]

# Which fields a reviewer may edit, per interrupt. Publication and obligation review accept
# approve/reject only in M1 (report editing arrives in M8, obligation editing in M5).
EDITABLE_FIELDS: dict[InterruptKind, frozenset[str]] = {
    "review_findings": frozenset({"coverage", "suggested_risk", "suggested_action", "rationale"}),
    "approve_tasks": frozenset({"title", "description", "owner_department"}),
    "approve_publication": frozenset(),
    "review_obligations": frozenset(),
}


class InterruptPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    approval_id: str
    interrupt: InterruptKind
    run_id: str
    tenant_id: str
    required_role: Role
    item_ids: list[str]
    items_needing_review: list[str] = Field(default_factory=list)


class ResumeDecision(BaseModel):
    """What the API sends to resume a paused run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    approval_id: str
    decision: Decision
    approver: Principal
    reason: str | None = Field(default=None, max_length=2000)
    edits: list[ApprovalEdit] = Field(default_factory=list)


def approval_id_for(run_id: object, kind: InterruptKind) -> str:
    return f"{kind}:{run_id}"


def _items(state: CaseState, kind: InterruptKind) -> tuple[list[str], list[str]]:
    if kind == "review_findings":
        return (
            [f.finding_id for f in state.findings],
            [f.finding_id for f in state.findings if f.needs_human_review],
        )
    if kind == "approve_tasks":
        return (
            [t.draft_id for t in state.draft_tasks],
            [t.draft_id for t in state.draft_tasks if t.needs_human_review],
        )
    if kind == "approve_publication":
        report = state.report
        return (
            ([report.report_id], [report.report_id] if report.needs_human_review else [])
            if (report)
            else ([], [])
        )
    return (
        [o.obligation_id for o in state.obligations if o.status == "suggested"],
        [],
    )


def has_items(state: CaseState, kind: InterruptKind) -> bool:
    return bool(_items(state, kind)[0])


def build_payload(state: CaseState, kind: InterruptKind) -> InterruptPayload:
    items, flagged = _items(state, kind)
    return InterruptPayload(
        approval_id=approval_id_for(state.run_id, kind),
        interrupt=kind,
        run_id=str(state.run_id),
        tenant_id=state.tenant_id,
        required_role=REQUIRED_ROLE,
        item_ids=items,
        items_needing_review=flagged,
    )


def check_resume(
    state: CaseState,
    kind: InterruptKind,
    decision: ResumeDecision,
    *,
    segregation_of_duties: bool,
) -> ResumeRefusal | None:
    """`None` if the decision may take effect, otherwise why not."""
    if decision.approval_id != approval_id_for(state.run_id, kind):
        return "wrong_approval"
    if decision.approver.tenant_id != state.tenant_id:
        return "wrong_tenant"
    if not decision.approver.role >= REQUIRED_ROLE:
        return "insufficient_role"
    if segregation_of_duties and decision.approver.user_id == state.principal.user_id:
        return "segregation_of_duties"
    if decision.decision in ("reject", "edit") and not (decision.reason or "").strip():
        return "reason_required"
    if decision.decision == "edit":
        allowed = EDITABLE_FIELDS[kind]
        if not allowed:
            return "decision_not_supported"
        items = set(_items(state, kind)[0])
        if not decision.edits or any(
            e.field not in allowed or e.item_id not in items for e in decision.edits
        ):
            return "invalid_edit"
        try:
            _apply(state, kind, decision)
        except ValidationError:
            return "invalid_edit"
    elif decision.edits:
        return "invalid_edit"
    return None


def _edited[M: BaseModel](item: M, item_id: str, edits: Sequence[ApprovalEdit]) -> M | None:
    changes = {e.field: e.value for e in edits if e.item_id == item_id}
    if not changes:
        return None
    # Re-validate so an edit can't put an invalid value (e.g. coverage="compliant") into state.
    return type(item).model_validate({**item.model_dump(), **changes})


def _apply(state: CaseState, kind: InterruptKind, decision: ResumeDecision) -> dict[str, Any]:
    """The state changes a valid decision makes. Pure: no side effects."""
    approver, reason, verdict = decision.approver, decision.reason, decision.decision
    if kind == "review_findings":
        findings = []
        for f in state.findings:
            edited = _edited(f, f.finding_id, decision.edits) if verdict == "edit" else None
            status = "rejected" if verdict == "reject" else ("edited" if edited else "accepted")
            findings.append(
                (edited or f).model_copy(
                    update={
                        "review_status": status,
                        "reviewer_id": approver.user_id,
                        "reviewer_reason": reason,
                    }
                )
            )
        return {"findings": findings}
    if kind == "approve_tasks":
        tasks = []
        for t in state.draft_tasks:
            edited_task = _edited(t, t.draft_id, decision.edits) if verdict == "edit" else None
            status = "cancelled" if verdict == "reject" else "approved"
            tasks.append((edited_task or t).model_copy(update={"status": status}))
        return {"draft_tasks": tasks}
    if kind == "approve_publication":
        if state.report is None or verdict == "reject":
            return {}
        return {"report": state.report.model_copy(update={"status": "approved"})}
    status = "rejected" if verdict == "reject" else "verified"
    return {
        "obligations": [
            o.model_copy(update={"status": status})
            for o in state.obligations
            if o.status == "suggested"
        ]
    }


def make_gate(kind: InterruptKind, deps: AgentDeps) -> NodeCallable[CaseState]:
    async def gate(state: CaseState) -> dict[str, Any]:
        if not has_items(state, kind):
            return {}
        if state.status != "awaiting_human":
            return {"status": "awaiting_human"}

        payload = build_payload(state, kind).model_dump(mode="json")
        while True:
            raw = interrupt(payload)
            try:
                decision = ResumeDecision.model_validate(raw)
            except ValidationError:
                continue
            refusal = check_resume(
                state, kind, decision, segregation_of_duties=deps.segregation_of_duties
            )
            if refusal is None:
                break

        record = ApprovalRecord(
            approval_id=decision.approval_id,
            interrupt=kind,
            decision=decision.decision,
            approver_id=decision.approver.user_id,
            approver_role=decision.approver.role,
            reason=decision.reason,
            edits=decision.edits,
            decided_at=deps.clock.now(),
        )
        await deps.tracer.audit(
            tenant_id=state.tenant_id,
            actor_type="user",
            actor_id=decision.approver.user_id,
            event_type="approval.decided",
            entity_type="agent_run",
            entity_id=str(state.run_id),
            run_id=str(state.run_id),
            payload={
                "approval_id": decision.approval_id,
                "interrupt": kind,
                "decision": decision.decision,
                "edited_items": len({e.item_id for e in decision.edits}),
            },
        )
        return {**_apply(state, kind, decision), "approvals": [record], "status": "running"}

    gate.__name__ = kind
    return gate


def route_after_gate(kind: InterruptKind) -> Callable[[CaseState], str]:
    def route(state: CaseState) -> str:
        return kind if state.status == "awaiting_human" else "supervisor"

    route.__name__ = f"route_after_{kind}"
    return route
