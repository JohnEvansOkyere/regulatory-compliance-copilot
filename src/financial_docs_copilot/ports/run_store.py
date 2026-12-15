"""Run persistence (INV-12, INV-13, INV-14).

Every read takes the caller's `tenant_id` and filters by it *in the query*: another tenant's run or
approval is simply not found. Audit events are append-only (no update or delete methods here, and
a database trigger in the Postgres adapter).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from pydantic import JsonValue

from financial_docs_copilot.domain.runs import (
    ApprovalRequest,
    ApprovalStatus,
    RunRecord,
    RunStatus,
)
from financial_docs_copilot.domain.runtime import AgentStepRecord, AuditEventRecord
from financial_docs_copilot.ports.run_recorder import RunRecorder


class DuplicateIdempotencyKey(Exception):
    """A run with this (tenant, idempotency key) already exists."""


class RunStore(RunRecorder, Protocol):
    async def create_run(self, run: RunRecord) -> None:
        """Raises `DuplicateIdempotencyKey` if the tenant already used the key."""
        ...

    async def get_run(self, tenant_id: str, run_id: str) -> RunRecord | None: ...

    async def find_by_idempotency_key(self, tenant_id: str, key: str) -> RunRecord | None: ...

    async def update_run(
        self,
        tenant_id: str,
        run_id: str,
        *,
        status: RunStatus,
        updated_at: datetime,
        budget: dict[str, JsonValue] | None = None,
        ended_at: datetime | None = None,
    ) -> None: ...

    async def list_runs_with_status(self, status: RunStatus) -> Sequence[RunRecord]:
        """System use only (startup recovery): not tenant-scoped, never exposed to callers."""
        ...

    async def list_steps(self, tenant_id: str, run_id: str) -> Sequence[AgentStepRecord]: ...

    async def list_audit(self, tenant_id: str, run_id: str) -> Sequence[AuditEventRecord]: ...

    async def upsert_approval(self, approval: ApprovalRequest) -> None:
        """Create a pending approval, or leave an existing one with the same ID untouched."""
        ...

    async def get_approval(self, tenant_id: str, approval_id: str) -> ApprovalRequest | None: ...

    async def list_approvals(
        self, tenant_id: str, status: ApprovalStatus | None = None
    ) -> Sequence[ApprovalRequest]: ...

    async def decide_approval(self, approval: ApprovalRequest) -> bool:
        """Mark a pending approval decided. False if it was no longer pending (lost a race)."""
        ...
