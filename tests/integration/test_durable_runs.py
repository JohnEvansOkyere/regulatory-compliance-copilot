"""Durable runs on Postgres: survive a restart, resume from the checkpoint (M1-AT7)."""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest

from financial_docs_copilot.adapters.llm.scripted_mock import ScriptedMockLLM
from financial_docs_copilot.agents.state import GapAnalysisRequest, QARequest
from financial_docs_copilot.bootstrap import Runtime, open_runtime
from financial_docs_copilot.core.clock import FixedClock
from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.core.ids import UuidGenerator
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.ports.llm import (
    LLMProvider,
    StructuredRequest,
    StructuredResponse,
    ToolExecutor,
    ToolLoopRequest,
    ToolLoopResponse,
    TurnHook,
)
from graph.harness import load_config
from graph.scripts import INTENT, gap_script, qa_script
from unit.agents.support import AS_OF, FIXTURES_ROOT

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

ANALYST = Principal(tenant_id="tenant-a", user_id="tenant-a-analyst", role=Role.ANALYST)
OFFICER = Principal(
    tenant_id="tenant-a", user_id="tenant-a-compliance_officer", role=Role.COMPLIANCE_OFFICER
)


class HangingLLM:
    """Blocks on its first call, so the runner can be killed mid-run."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()

    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
        self.entered.set()
        await asyncio.Event().wait()
        raise AssertionError

    async def tool_loop(
        self, request: ToolLoopRequest, execute: ToolExecutor, on_turn: TurnHook
    ) -> ToolLoopResponse:
        self.entered.set()
        await asyncio.Event().wait()
        raise AssertionError


STORAGE_ROOT = tempfile.mkdtemp(prefix="regcomply-it-storage-")


@asynccontextmanager
async def runtime(url: str, llm: LLMProvider) -> AsyncIterator[Runtime]:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        APP_ENV="test",
        DATABASE_URL=url,
        CHECKPOINTER="postgres",
        TOOL_FIXTURES_PATH=str(FIXTURES_ROOT),
        STORAGE_ROOT=STORAGE_ROOT,  # startup corpus sync: never the real storage root
    )
    async with open_runtime(
        settings,
        load_config(),
        clock=FixedClock(datetime(2026, 6, 30, 9, 0, tzinfo=UTC)),
        ids=UuidGenerator(),
        llm=llm,
    ) as rt:
        yield rt


async def test_m1_at7_restart_after_interrupt_resumes_without_duplicate_steps(
    database_url: str,
) -> None:
    async with runtime(database_url, ScriptedMockLLM(gap_script())) as first:
        run, _ = await first.runner.launch(
            ANALYST, GapAnalysisRequest(policy_id="pol-a-aml"), as_of=AS_OF, idempotency_key="k"
        )
        await first.runner.wait_idle()
        paused = await first.store.get_run("tenant-a", run.run_id)
        assert paused is not None
        assert paused.status == "awaiting_human"
        before = await first.store.list_steps("tenant-a", run.run_id)
        (approval,) = await first.store.list_approvals("tenant-a", "pending")
    # The first runner is gone: new store connection, new checkpointer, new graph.
    # The new model has no script at all, so any re-executed agent work would fail the run.
    async with runtime(database_url, ScriptedMockLLM([])) as second:
        await second.runner.decide(
            OFFICER, approval.approval_id, decision="approve", reason=None, edits=[]
        )
        await second.runner.wait_idle()
        done = await second.store.get_run("tenant-a", run.run_id)
        assert done is not None
        assert done.status == "completed"
        assert done.ended_at is not None
        after = await second.store.list_steps("tenant-a", run.run_id)
        assert [s.step_id for s in after] == [s.step_id for s in before]  # nothing re-ran
        assessed = [s.item_id for s in after if s.node == "gap_analysis" and s.kind == "llm"]
        assert sorted(assessed) == ["obl-cdd-verify", "obl-records-6y", "obl-str-24h"]
        view = await second.runner.view(OFFICER, run.run_id)
        assert view.state is not None
        assert {f.review_status for f in view.state.findings} == {"accepted"}
        assert len(view.state.findings) == 3
        audit = [e.event_type for e in await second.store.list_audit("tenant-a", run.run_id)]
        assert audit == ["run.started", "approval.decided"]


async def test_decision_recorded_just_before_a_crash_is_applied_on_restart(
    database_url: str,
) -> None:
    """Security review: a crash between recording a decision and resuming must not lose it."""
    async with runtime(database_url, ScriptedMockLLM(gap_script())) as first:
        run, _ = await first.runner.launch(
            ANALYST, GapAnalysisRequest(policy_id="pol-a-aml"), as_of=AS_OF, idempotency_key="sod"
        )
        await first.runner.wait_idle()
        (approval,) = await first.store.list_approvals("tenant-a", "pending")
        # Exactly what `decide` persists before it resumes the graph; then the process "dies".
        resume = {
            "approval_id": approval.approval_id,
            "decision": "approve",
            "approver": OFFICER.model_dump(mode="json"),
            "reason": None,
            "edits": [],
        }
        decided = approval.model_copy(
            update={
                "status": "decided",
                "decision": "approve",
                "decided_by": OFFICER.user_id,
                "decided_at": datetime(2026, 6, 30, 9, 5, tzinfo=UTC),
                "resume": resume,
            }
        )
        assert await first.store.decide_approval(decided)
        await first.store.update_run(
            "tenant-a", run.run_id, status="running", updated_at=decided.decided_at
        )
    async with runtime(database_url, ScriptedMockLLM([])) as second:
        await second.runner.wait_idle()
        done = await second.store.get_run("tenant-a", run.run_id)
        assert done is not None
        assert done.status == "completed"
        view = await second.runner.view(OFFICER, run.run_id)
        assert view.state is not None
        assert {f.review_status for f in view.state.findings} == {"accepted"}
        audit = [e.event_type for e in await second.store.list_audit("tenant-a", run.run_id)]
        assert audit == ["run.started", "approval.decided"]
        assert await second.store.list_approvals("tenant-a", "pending") == []


async def test_crashed_run_is_recovered_from_its_checkpoint(database_url: str) -> None:
    hanging = HangingLLM()
    async with runtime(database_url, hanging) as first:
        run, _ = await first.runner.launch(
            ANALYST,
            QARequest(question="How long must records be kept?"),
            as_of=AS_OF,
            idempotency_key="crash",
        )
        await asyncio.wait_for(hanging.entered.wait(), timeout=10)
    # Killed mid-research: the run record still says "running".
    async with runtime(database_url, ScriptedMockLLM([INTENT, *qa_script()])) as second:
        await second.runner.wait_idle()
        recovered = await second.store.get_run("tenant-a", run.run_id)
        assert recovered is not None
        assert recovered.status == "completed"
        view = await second.runner.view(ANALYST, run.run_id)
        assert view.state is not None
        assert view.state.answer is not None
        assert [c.claim_id for c in view.state.answer.claims] == ["c1"]
