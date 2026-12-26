"""`RunStore` on Postgres via async SQLAlchemy (INV-12, INV-13, INV-14).

Every tenant-facing query has `tenant_id = :tenant` in its WHERE clause. Audit events are only
ever inserted; the `0001` migration adds a trigger that rejects UPDATE, DELETE and TRUNCATE.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import JsonValue
from sqlalchemy import insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from financial_docs_copilot.adapters.persistence.tables import (
    agent_runs,
    agent_steps,
    approvals,
    audit_events,
)
from financial_docs_copilot.domain.runs import ApprovalRequest, ApprovalStatus, RunRecord, RunStatus
from financial_docs_copilot.domain.runtime import AgentStepRecord, AuditEventRecord
from financial_docs_copilot.ports.run_store import DuplicateIdempotencyKey


def _run(row: Any) -> RunRecord:
    return RunRecord(
        run_id=str(row.id),
        tenant_id=row.tenant_id,
        task_type=row.task_type,
        principal_id=row.principal_id,
        principal_role=row.principal_role,
        status=row.status,
        graph_version=row.graph_version,
        as_of=row.as_of,
        request=row.request_json,
        idempotency_key=row.idempotency_key,
        request_hash=row.request_hash,
        budget=row.budget_json,
        started_at=row.started_at,
        updated_at=row.updated_at,
        ended_at=row.ended_at,
    )


def _step(row: Any) -> AgentStepRecord:
    return AgentStepRecord(
        step_id=row.id,
        run_id=str(row.run_id),
        tenant_id=row.tenant_id,
        node=row.node,
        mode=row.mode,
        kind=row.kind,
        tool_name=row.tool_name,
        input_redacted=row.input_redacted,
        output_redacted=row.output_redacted,
        model=row.model,
        prompt_version=row.prompt_version,
        tokens_in=row.tokens_in,
        tokens_out=row.tokens_out,
        latency_ms=row.latency_ms,
        outcome=row.outcome,
        item_id=row.item_id,
        created_at=row.created_at,
    )


def _audit(row: Any) -> AuditEventRecord:
    return AuditEventRecord(
        event_id=row.id,
        tenant_id=row.tenant_id,
        actor_type=row.actor_type,
        actor_id=row.actor_id,
        event_type=row.event_type,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        run_id=row.run_id,
        correlation_id=row.correlation_id,
        payload_redacted=row.payload_redacted,
        created_at=row.created_at,
    )


def _approval(row: Any) -> ApprovalRequest:
    return ApprovalRequest(
        approval_id=row.id,
        run_id=str(row.run_id),
        tenant_id=row.tenant_id,
        interrupt=row.interrupt,
        required_role=row.required_role,
        item_ids=row.item_ids,
        items_needing_review=row.items_needing_review,
        status=row.status,
        decision=row.decision,
        decided_by=row.decided_by,
        reason=row.reason,
        created_at=row.created_at,
        decided_at=row.decided_at,
        resume=row.resume_payload,
    )


# The newest Alembic revision (zero-padded, so text order is version order). A test keeps this
# equal to the head of alembic/versions.
REQUIRED_SCHEMA = "0005"


class SqlRunStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @classmethod
    def from_url(cls, url: str) -> SqlRunStore:
        return cls(create_async_engine(url, pool_pre_ping=True))

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    async def aclose(self) -> None:
        await self._engine.dispose()

    async def ready(self) -> bool:
        """The database answers and its schema is at least the one this code needs. A newer schema
        is fine, so the database can be migrated before the new app version starts."""
        async with self._engine.connect() as conn:
            row = (await conn.execute(text("SELECT version_num FROM alembic_version"))).first()
        return row is not None and str(row[0]) >= REQUIRED_SCHEMA

    # ------------------------------------------------------------ recorder

    async def record_step(self, step: AgentStepRecord) -> None:
        data = step.model_dump(mode="json")
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(agent_steps).values(
                    id=step.step_id,
                    run_id=step.run_id,
                    tenant_id=step.tenant_id,
                    node=step.node,
                    mode=step.mode,
                    kind=step.kind,
                    tool_name=step.tool_name,
                    input_redacted=data["input_redacted"],
                    output_redacted=data["output_redacted"],
                    model=step.model,
                    prompt_version=step.prompt_version,
                    tokens_in=step.tokens_in,
                    tokens_out=step.tokens_out,
                    latency_ms=step.latency_ms,
                    outcome=step.outcome,
                    item_id=step.item_id,
                    created_at=step.created_at,
                )
            )

    async def record_audit(self, event: AuditEventRecord) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(audit_events).values(
                    id=event.event_id,
                    tenant_id=event.tenant_id,
                    actor_type=event.actor_type,
                    actor_id=event.actor_id,
                    event_type=event.event_type,
                    entity_type=event.entity_type,
                    entity_id=event.entity_id,
                    run_id=event.run_id,
                    correlation_id=event.correlation_id,
                    payload_redacted=event.payload_redacted,
                    created_at=event.created_at,
                )
            )

    # ------------------------------------------------------------ runs

    async def create_run(self, run: RunRecord) -> None:
        try:
            async with self._engine.begin() as conn:
                await conn.execute(
                    insert(agent_runs).values(
                        id=run.run_id,
                        tenant_id=run.tenant_id,
                        task_type=run.task_type,
                        principal_id=run.principal_id,
                        principal_role=run.principal_role.value,
                        status=run.status,
                        graph_version=run.graph_version,
                        as_of=run.as_of,
                        request_json=run.request,
                        idempotency_key=run.idempotency_key,
                        request_hash=run.request_hash,
                        budget_json=run.budget,
                        started_at=run.started_at,
                        updated_at=run.updated_at,
                        ended_at=run.ended_at,
                    )
                )
        except IntegrityError as exc:
            if "uq_agent_runs_tenant_idempotency" in str(exc.orig):
                raise DuplicateIdempotencyKey(run.idempotency_key or "") from None
            raise

    async def get_run(self, tenant_id: str, run_id: str) -> RunRecord | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(agent_runs).where(
                        agent_runs.c.tenant_id == tenant_id, agent_runs.c.id == run_id
                    )
                )
            ).first()
        return _run(row) if row else None

    async def find_by_idempotency_key(self, tenant_id: str, key: str) -> RunRecord | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(agent_runs).where(
                        agent_runs.c.tenant_id == tenant_id,
                        agent_runs.c.idempotency_key == key,
                    )
                )
            ).first()
        return _run(row) if row else None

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
        values: dict[str, Any] = {"status": status, "updated_at": updated_at}
        if budget is not None:
            values["budget_json"] = budget
        if ended_at is not None:
            values["ended_at"] = ended_at
        async with self._engine.begin() as conn:
            await conn.execute(
                update(agent_runs)
                .where(agent_runs.c.tenant_id == tenant_id, agent_runs.c.id == run_id)
                .values(**values)
            )

    async def list_runs_with_status(self, status: RunStatus) -> Sequence[RunRecord]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(agent_runs).where(agent_runs.c.status == status))
            return [_run(row) for row in rows]

    async def list_steps(self, tenant_id: str, run_id: str) -> Sequence[AgentStepRecord]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(agent_steps)
                .where(agent_steps.c.tenant_id == tenant_id, agent_steps.c.run_id == run_id)
                .order_by(agent_steps.c.seq)
            )
            return [_step(row) for row in rows]

    async def list_audit(self, tenant_id: str, run_id: str) -> Sequence[AuditEventRecord]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(audit_events)
                .where(audit_events.c.tenant_id == tenant_id, audit_events.c.run_id == run_id)
                .order_by(audit_events.c.seq)
            )
            return [_audit(row) for row in rows]

    # ------------------------------------------------------------ approvals

    async def upsert_approval(self, approval: ApprovalRequest) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                pg_insert(approvals)
                .values(
                    id=approval.approval_id,
                    run_id=approval.run_id,
                    tenant_id=approval.tenant_id,
                    interrupt=approval.interrupt,
                    required_role=approval.required_role.value,
                    item_ids=approval.item_ids,
                    items_needing_review=approval.items_needing_review,
                    status=approval.status,
                    decision=approval.decision,
                    decided_by=approval.decided_by,
                    reason=approval.reason,
                    created_at=approval.created_at,
                    decided_at=approval.decided_at,
                    resume_payload=approval.resume,
                )
                .on_conflict_do_nothing(index_elements=["id"])
            )

    async def get_approval(self, tenant_id: str, approval_id: str) -> ApprovalRequest | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(approvals).where(
                        approvals.c.tenant_id == tenant_id, approvals.c.id == approval_id
                    )
                )
            ).first()
        return _approval(row) if row else None

    async def list_approvals(
        self, tenant_id: str, status: ApprovalStatus | None = None
    ) -> Sequence[ApprovalRequest]:
        query = select(approvals).where(approvals.c.tenant_id == tenant_id)
        if status is not None:
            query = query.where(approvals.c.status == status)
        async with self._engine.connect() as conn:
            rows = await conn.execute(query.order_by(approvals.c.created_at, approvals.c.id))
            return [_approval(row) for row in rows]

    async def decide_approval(self, approval: ApprovalRequest) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                update(approvals)
                .where(
                    approvals.c.tenant_id == approval.tenant_id,
                    approvals.c.id == approval.approval_id,
                    approvals.c.status == "pending",
                )
                .values(
                    status=approval.status,
                    decision=approval.decision,
                    decided_by=approval.decided_by,
                    reason=approval.reason,
                    decided_at=approval.decided_at,
                    resume_payload=approval.resume,
                )
            )
            return result.rowcount == 1
