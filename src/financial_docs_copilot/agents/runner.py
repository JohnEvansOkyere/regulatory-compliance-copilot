"""In-process run execution: launch, approve, recover (M1 spec: no queue; ADR-003).

- `launch` creates the run record (idempotent per tenant and `Idempotency-Key`), seeds the state
  and starts the graph in a background task.
- After each execution segment, the runner reads the checkpoint. A pending interrupt becomes a
  pending approval and the run is `awaiting_human`; otherwise the run takes the graph's status.
- `decide` checks the decision (`hitl.check_resume`: role, tenant, SoD, valid edits), audits a
  refusal, marks the approval decided exactly once, and resumes the graph from its checkpoint.
- `recover` (at startup) resumes runs left `running` by a crash. Paused runs simply keep waiting.
Durability comes from the checkpointer: with Postgres, runs survive restarts (M1-AT7).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import structlog
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from pydantic import JsonValue, ValidationError

from financial_docs_copilot.agents.events import RunEventBus
from financial_docs_copilot.agents.graph import CompiledGraph
from financial_docs_copilot.agents.hitl import InterruptPayload, ResumeDecision, check_resume
from financial_docs_copilot.agents.state import (
    GRAPH_VERSION,
    CaseState,
    ReportRequest,
    TaskRequest,
    Turn,
)
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.core.ids import IdGenerator
from financial_docs_copilot.domain.access import Principal
from financial_docs_copilot.domain.approvals import ApprovalEdit, Decision
from financial_docs_copilot.domain.runs import (
    TERMINAL_RUN_STATUSES,
    ApprovalRequest,
    ApprovalStatus,
    RunRecord,
    RunStatus,
)
from financial_docs_copilot.domain.runtime import AgentStepRecord
from financial_docs_copilot.ports.run_store import DuplicateIdempotencyKey, RunStore

log = structlog.get_logger(__name__)

_RUN_NAMESPACE = uuid.UUID("6f1d3c52-6a1e-4f5e-9a57-2c3b8f0d1e42")
_SOURCE_TASK = {"gap": "gap_analysis", "change": "change_analysis"}


class RunNotFound(Exception):
    pass


class ApprovalNotFound(Exception):
    pass


class ApprovalNotPending(Exception):
    pass


class IdempotencyMismatch(Exception):
    """The key was used before with a different request."""


class ReportAsOfMismatch(Exception):
    """A report run must use its source run's as-of date."""


class SourceRunUnavailable(Exception):
    """A report's source run doesn't exist for this tenant, has the wrong type, or isn't done."""


class ApprovalRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RunView:
    run: RunRecord
    state: CaseState | None


def request_hash(request: TaskRequest, as_of: date) -> str:
    canonical = json.dumps(
        {"request": request.model_dump(mode="json"), "as_of": as_of.isoformat()},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


class Runner:
    def __init__(
        self,
        graph: CompiledGraph,
        store: RunStore,
        tracer: Tracer,
        *,
        clock: Clock,
        ids: IdGenerator,
        events: RunEventBus,
        segregation_of_duties: bool,
    ) -> None:
        self._graph = graph
        self._store = store
        self._tracer = tracer
        self._clock = clock
        self._ids = ids
        self.events = events
        self._sod = segregation_of_duties
        self._tasks: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _thread(run_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": run_id}}

    async def _state(self, run_id: str) -> CaseState | None:
        snapshot = await self._graph.aget_state(self._thread(run_id))
        if not snapshot.values:
            return None
        try:
            return CaseState.model_validate(snapshot.values)
        except ValidationError:
            return None

    def _spawn(self, run: RunRecord, value: Any) -> None:
        task = asyncio.create_task(self._execute(run, value), name=f"run-{run.run_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def wait_idle(self) -> None:
        """Wait for every background segment to finish (tests and orderly shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def wait(self, principal: Principal, run_id: str) -> RunView:
        """Wait until the run pauses or ends, then return it. A run whose events this process
        doesn't have (e.g. after a restart) is returned as stored."""
        view = await self.view(principal, run_id)
        if view.run.status == "running" and self.events.has_history(run_id):
            async for _ in self.events.subscribe(run_id):
                pass
            view = await self.view(principal, run_id)
        return view

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)

    # ------------------------------------------------------------ launch

    async def launch(
        self,
        principal: Principal,
        request: TaskRequest,
        *,
        as_of: date | None,
        idempotency_key: str,
        history: Sequence[Turn] = (),
    ) -> tuple[RunRecord, bool]:
        """Start a run. Returns `(run, created)`; `created` is False for an idempotent replay.
        `history` is the conversation so far, for follow-up questions.

        A report run is judged as of its source run's date: its findings and evidence were
        assessed on that date. Asking for a different date is refused, not silently changed.
        """
        seed, source_as_of = await self._seed(principal, request)
        if source_as_of is not None:
            if as_of is not None and as_of != source_as_of:
                raise ReportAsOfMismatch
            as_of = source_as_of
        as_of = as_of or self._clock.now().date()
        digest = request_hash(request, as_of)
        existing = await self._store.find_by_idempotency_key(principal.tenant_id, idempotency_key)
        if existing is not None:
            if existing.request_hash != digest:
                raise IdempotencyMismatch
            return existing, False

        run_uuid = uuid.uuid5(_RUN_NAMESPACE, self._ids.new_id())
        state = CaseState(
            run_id=run_uuid,
            tenant_id=principal.tenant_id,
            principal=principal,
            task_type=request.kind,
            request=request,
            as_of=as_of,
            conversation=list(history),
            **seed,
        )
        now = self._clock.now()
        run = RunRecord(
            run_id=str(run_uuid),
            tenant_id=principal.tenant_id,
            task_type=request.kind,
            principal_id=principal.user_id,
            principal_role=principal.role,
            status="running",
            graph_version=GRAPH_VERSION,
            as_of=as_of,
            request=request.model_dump(mode="json"),
            idempotency_key=idempotency_key,
            request_hash=digest,
            started_at=now,
            updated_at=now,
        )
        try:
            await self._store.create_run(run)
        except DuplicateIdempotencyKey:
            raced = await self._store.find_by_idempotency_key(principal.tenant_id, idempotency_key)
            if raced is None or raced.request_hash != digest:
                raise IdempotencyMismatch from None
            return raced, False

        await self._tracer.audit(
            tenant_id=principal.tenant_id,
            actor_type="user",
            actor_id=principal.user_id,
            event_type="run.started",
            entity_type="agent_run",
            entity_id=run.run_id,
            run_id=run.run_id,
            payload={"task_type": request.kind, "graph_version": GRAPH_VERSION},
        )
        self.events.publish(run.run_id, {"type": "status", "status": "running"})
        self._spawn(run, state)
        return run, True

    async def _seed(
        self, principal: Principal, request: TaskRequest
    ) -> tuple[dict[str, Any], date | None]:
        """A report run starts from its source run's state; the reporting node keeps only
        approved items."""
        if not isinstance(request, ReportRequest):
            return {}, None
        source = await self._store.get_run(principal.tenant_id, request.source_run_id)
        if (
            source is None
            or source.task_type != _SOURCE_TASK[request.report_kind]
            or source.status != "completed"
        ):
            raise SourceRunUnavailable
        state = await self._state(source.run_id)
        if state is None:
            raise SourceRunUnavailable
        return {
            "findings": state.findings,
            "changes": state.changes,
            "draft_tasks": state.draft_tasks,
            "evidence": state.evidence,
            "obligations": state.obligations,
        }, source.as_of

    # ------------------------------------------------------------ execution

    async def _execute(self, run: RunRecord, value: Any) -> None:
        thread = self._thread(run.run_id)
        status: RunStatus
        try:
            # durability="sync": each checkpoint is written before the next step starts, so a
            # crash never loses a completed step (M1-AT7).
            async for update in self._graph.astream(
                value, thread, stream_mode="updates", durability="sync"
            ):
                for node in update:
                    if node != "__interrupt__":
                        self.events.publish(run.run_id, {"type": "node", "node": node})
            snapshot = await self._graph.aget_state(thread)
            state = await self._state(run.run_id)
            if state is None:
                status = "failed"
            elif snapshot.interrupts:
                await self._open_approvals(run, [i.value for i in snapshot.interrupts])
                status = "awaiting_human"
            else:
                status = state.status if state.status in TERMINAL_RUN_STATUSES else "failed"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("run_failed", run_id=run.run_id, error_type=type(exc).__name__)
            state, status = None, "failed"

        now = self._clock.now()
        budget: dict[str, JsonValue] | None = (
            state.budget.model_dump(mode="json") if state is not None else None
        )
        await self._store.update_run(
            run.tenant_id,
            run.run_id,
            status=status,
            updated_at=now,
            budget=budget,
            ended_at=now if status in TERMINAL_RUN_STATUSES else None,
        )
        self.events.publish(run.run_id, {"type": "status", "status": status})

    async def _open_approvals(self, run: RunRecord, payloads: Sequence[Any]) -> None:
        for raw in payloads:
            payload = InterruptPayload.model_validate(raw)
            await self._store.upsert_approval(
                ApprovalRequest(
                    approval_id=payload.approval_id,
                    run_id=run.run_id,
                    tenant_id=run.tenant_id,
                    interrupt=payload.interrupt,
                    required_role=payload.required_role,
                    item_ids=payload.item_ids,
                    items_needing_review=payload.items_needing_review,
                    created_at=self._clock.now(),
                )
            )
            self.events.publish(
                run.run_id,
                {
                    "type": "approval",
                    "approval_id": payload.approval_id,
                    "interrupt": payload.interrupt,
                },
            )

    # ------------------------------------------------------------ approvals

    async def decide(
        self,
        principal: Principal,
        approval_id: str,
        *,
        decision: Decision,
        reason: str | None,
        edits: Sequence[ApprovalEdit],
    ) -> RunRecord:
        approval = await self._store.get_approval(principal.tenant_id, approval_id)
        if approval is None:
            raise ApprovalNotFound
        if approval.status != "pending":
            raise ApprovalNotPending
        run = await self._store.get_run(principal.tenant_id, approval.run_id)
        state = await self._state(approval.run_id)
        if run is None or state is None:
            raise ApprovalNotFound

        resume = ResumeDecision(
            approval_id=approval_id,
            decision=decision,
            approver=principal,
            reason=reason,
            edits=list(edits),
        )
        refusal = check_resume(state, approval.interrupt, resume, segregation_of_duties=self._sod)
        if refusal is not None:
            await self._tracer.audit(
                tenant_id=principal.tenant_id,
                actor_type="user",
                actor_id=principal.user_id,
                event_type="approval.refused",
                entity_type="approval",
                entity_id=approval_id,
                run_id=run.run_id,
                payload={"reason": refusal, "decision": decision},
            )
            raise ApprovalRefused(refusal)

        resume_payload = resume.model_dump(mode="json")
        decided = approval.model_copy(
            update={
                "resume": resume_payload,
                "status": "decided",
                "decision": decision,
                "decided_by": principal.user_id,
                "reason": reason,
                "decided_at": self._clock.now(),
            }
        )
        if not await self._store.decide_approval(decided):
            raise ApprovalNotPending
        await self._store.update_run(
            run.tenant_id, run.run_id, status="running", updated_at=self._clock.now()
        )
        self.events.publish(run.run_id, {"type": "status", "status": "running"})
        self._spawn(run, Command(resume=resume_payload))
        return run.model_copy(update={"status": "running"})

    # ------------------------------------------------------------ reads and recovery

    async def view(self, principal: Principal, run_id: str) -> RunView:
        run = await self._store.get_run(principal.tenant_id, run_id)
        if run is None:
            raise RunNotFound
        return RunView(run=run, state=await self._state(run_id))

    async def steps(self, principal: Principal, run_id: str) -> Sequence[AgentStepRecord]:
        return await self._store.list_steps(principal.tenant_id, run_id)

    async def approvals(
        self, principal: Principal, status: ApprovalStatus | None
    ) -> Sequence[ApprovalRequest]:
        return await self._store.list_approvals(principal.tenant_id, status)

    async def recover(self) -> int:
        """Resume runs a crash left `running`, from their last checkpoint.

        - Mid-run: continue from the last checkpoint.
        - Paused at a gate whose approval was decided but not yet applied (the crash came between
          `decide` and the resume): replay the stored decision into the gate, which re-checks it.
        - Paused at a gate with nothing decided: re-open the approval and wait.
        - Never checkpointed: nothing to resume from, so the run fails safely.
        """
        stranded = await self._store.list_runs_with_status("running")
        for run in stranded:
            snapshot = await self._graph.aget_state(self._thread(run.run_id))
            if not snapshot.values:
                log.warning("run_unrecoverable", run_id=run.run_id)
                now = self._clock.now()
                await self._store.update_run(
                    run.tenant_id, run.run_id, status="failed", updated_at=now, ended_at=now
                )
                continue
            pending = [i.value for i in snapshot.interrupts]
            if pending:
                approval_id = InterruptPayload.model_validate(pending[0]).approval_id
                approval = await self._store.get_approval(run.tenant_id, approval_id)
                if approval is not None and approval.resume is not None:
                    log.info("run_recovered", run_id=run.run_id, resume="decision")
                    self._spawn(run, Command(resume=approval.resume))
                else:
                    await self._open_approvals(run, pending)
                    await self._store.update_run(
                        run.tenant_id,
                        run.run_id,
                        status="awaiting_human",
                        updated_at=self._clock.now(),
                    )
                continue
            log.info("run_recovered", run_id=run.run_id, resume="checkpoint")
            self._spawn(run, None)
        return len(stranded)
