"""In-memory `RunStore` for unit and API tests. Same tenant filtering as the real store."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from pydantic import JsonValue

from financial_docs_copilot.adapters.memory.run_recorder import InMemoryRunRecorder
from financial_docs_copilot.domain.runs import ApprovalRequest, ApprovalStatus, RunRecord, RunStatus
from financial_docs_copilot.domain.runtime import AgentStepRecord, AuditEventRecord
from financial_docs_copilot.ports.run_store import DuplicateIdempotencyKey


class InMemoryRunStore(InMemoryRunRecorder):
    def __init__(self) -> None:
        super().__init__()
        self._runs: dict[str, RunRecord] = {}
        self._approvals: dict[str, ApprovalRequest] = {}

    async def create_run(self, run: RunRecord) -> None:
        if run.idempotency_key and await self.find_by_idempotency_key(
            run.tenant_id, run.idempotency_key
        ):
            raise DuplicateIdempotencyKey(run.idempotency_key)
        self._runs[run.run_id] = run

    async def get_run(self, tenant_id: str, run_id: str) -> RunRecord | None:
        run = self._runs.get(run_id)
        return run if run is not None and run.tenant_id == tenant_id else None

    async def find_by_idempotency_key(self, tenant_id: str, key: str) -> RunRecord | None:
        return next(
            (
                r
                for r in self._runs.values()
                if r.tenant_id == tenant_id and r.idempotency_key == key
            ),
            None,
        )

    async def update_run(
        self,
        tenant_id: str,
        run_id: str,
        *,
        status: RunStatus,
        updated_at: datetime,
        budget: dict[str, JsonValue] | None = None,
        ended_at: datetime | None = None,
    ) -> None:
        run = self._runs.get(run_id)
        if run is None or run.tenant_id != tenant_id:
            return
        changes: dict[str, object] = {"status": status, "updated_at": updated_at}
        if budget is not None:
            changes["budget"] = budget
        if ended_at is not None:
            changes["ended_at"] = ended_at
        self._runs[run_id] = run.model_copy(update=changes)

    async def list_runs_with_status(self, status: RunStatus) -> Sequence[RunRecord]:
        return [r for r in self._runs.values() if r.status == status]

    async def list_steps(self, tenant_id: str, run_id: str) -> Sequence[AgentStepRecord]:
        return [s for s in self.steps if s.tenant_id == tenant_id and s.run_id == run_id]

    async def list_audit(self, tenant_id: str, run_id: str) -> Sequence[AuditEventRecord]:
        return [e for e in self.audit_events if e.tenant_id == tenant_id and e.run_id == run_id]

    async def upsert_approval(self, approval: ApprovalRequest) -> None:
        self._approvals.setdefault(approval.approval_id, approval)

    async def get_approval(self, tenant_id: str, approval_id: str) -> ApprovalRequest | None:
        found = self._approvals.get(approval_id)
        return found if found is not None and found.tenant_id == tenant_id else None

    async def list_approvals(
        self, tenant_id: str, status: ApprovalStatus | None = None
    ) -> Sequence[ApprovalRequest]:
        return [
            a
            for a in self._approvals.values()
            if a.tenant_id == tenant_id and (status is None or a.status == status)
        ]

    async def decide_approval(self, approval: ApprovalRequest) -> bool:
        current = self._approvals.get(approval.approval_id)
        if (
            current is None
            or current.tenant_id != approval.tenant_id
            or current.status != "pending"
        ):
            return False
        self._approvals[approval.approval_id] = approval
        return True
