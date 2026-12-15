"""Regulatory Monitoring Agent (workflow, AGENTIC_DESIGN §4).

Diff two versions (deterministic tools), find affected policy segments, and draft remediation
tasks with one validated LLM call. Drafts that point at a change that doesn't exist are dropped
(INV-04). Drafts become tasks only via `approve_tasks` (INV-11).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import TERMINAL_STATUSES, NodeKit, Update
from financial_docs_copilot.agents.state import CaseState, ChangeAnalysisRequest
from financial_docs_copilot.agents.tools.schemas import (
    DiffObligationsResult,
    DiffVersionsResult,
    SearchPolicyResult,
)
from financial_docs_copilot.domain.changes import ObligationChange, RemediationTaskDraft
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.services.decision_language import decision_language_violations

AGENT = "monitoring"


class TaskDraftOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    owner_department: str | None = None


class TaskDrafts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: list[TaskDraftOutput]


async def monitoring(state: CaseState, deps: AgentDeps) -> Update:
    if not isinstance(state.request, ChangeAnalysisRequest):
        return {}
    request = state.request
    kit = NodeKit.for_state(deps, AGENT, state)
    pair: dict[str, JsonValue] = {
        "from_version_id": request.from_version_id,
        "to_version_id": request.to_version_id,
    }

    await kit.tool("diff_versions", pair, DiffVersionsResult)
    diffed = await kit.tool("diff_obligations", pair, DiffObligationsResult)
    if kit.out_of_budget():
        return kit.finish(status="escalated")
    changes: list[ObligationChange] = list(diffed.changes) if diffed else []

    for index, change in enumerate(changes):
        found = await kit.tool(
            "search_policy", {"query": change.rationale, "top_k": 3}, SearchPolicyResult
        )
        if kit.out_of_budget():
            return kit.finish(changes=changes, status="escalated")
        if found is not None:
            changes[index] = change.model_copy(
                update={"affected_policy_segment_ids": [h.segment.segment_id for h in found.hits]}
            )

    if not changes:
        return kit.finish(changes=[])

    outcome = await kit.structured(
        TaskDrafts,
        "monitoring/draft_task",
        {
            "changes": [
                {
                    "change_id": c.change_id,
                    "change_type": c.change_type,
                    "rationale": c.rationale,
                    "affected_policy_segment_ids": list(c.affected_policy_segment_ids),
                }
                for c in changes
            ]
        },
    )
    if outcome.value is None:
        if outcome.budget_exceeded:
            return kit.finish(changes=changes, status="escalated")
        flagged = [c.model_copy(update={"needs_human_review": True}) for c in changes]
        kit.errors.append(
            SafeError(
                code="task_drafting_invalid",
                message="Task drafting output was invalid; changes need human review.",
                node=AGENT,
            )
        )
        return kit.finish(changes=flagged)

    change_ids = {c.change_id for c in changes}
    drafts = [
        RemediationTaskDraft(
            draft_id=f"task-{task.source_id}-{index}",
            source="obligation_change",
            source_id=task.source_id,
            title=task.title,
            description=task.description,
            owner_department=task.owner_department,
            needs_human_review=bool(
                decision_language_violations(f"{task.title}. {task.description}")
            ),
        )
        for index, task in enumerate(outcome.value.tasks, start=1)
        if task.source_id in change_ids
    ]
    if len(drafts) != len(outcome.value.tasks):
        kit.errors.append(
            SafeError(
                code="unknown_source_dropped",
                message="A drafted task referenced an unknown change and was dropped.",
                node=AGENT,
            )
        )
    return kit.finish(changes=changes, draft_tasks=drafts)


def route_after_monitoring(state: CaseState) -> Literal["approve_tasks", "supervisor"]:
    if state.status in TERMINAL_STATUSES or not state.draft_tasks:
        return "supervisor"
    return "approve_tasks"
