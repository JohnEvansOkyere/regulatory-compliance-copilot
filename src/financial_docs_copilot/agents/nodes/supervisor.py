"""Supervisor: classify, plan, route, decide completion (workflow mode, AGENTIC_DESIGN §4).

The plan is a fixed template per task type, split into *segments*. The supervisor starts a
segment; the graph's edges carry it; control returns to the supervisor at its end. Each visit
costs one routing step from the supervisor's budget (10 per run).
"""

from __future__ import annotations

from typing import Literal

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import TERMINAL_STATUSES, NodeKit, Update
from financial_docs_copilot.agents.state import (
    CaseState,
    PlanNode,
    PlanStep,
    QARequest,
    TaskType,
)
from financial_docs_copilot.agents.tools.schemas import ClassifyIntentResult
from financial_docs_copilot.domain.evidence import AnswerDraft
from financial_docs_copilot.services.compliance_guard import (
    compliance_refusal,
    is_compliance_question,
)

AGENT = "supervisor"

PLAN_TEMPLATES: dict[TaskType, list[list[PlanNode]]] = {
    "qa": [["research", "citation_verifier"]],
    # Research scopes the in-scope obligations first (the dotted RRA -> GAA edge in §2).
    "gap_analysis": [
        ["research", "citation_verifier"],
        ["policy_analysis", "gap_analysis", "review_findings"],
    ],
    "change_analysis": [["monitoring", "approve_tasks"]],
    "report": [["reporting", "approve_publication"]],
}

SupervisorRoute = Literal["research", "policy_analysis", "monitoring", "reporting", "__end__"]


def build_plan(task_type: TaskType) -> list[PlanStep]:
    return [
        PlanStep(step_id=f"s{segment}.{index}", segment=segment, node=node)
        for segment, nodes in enumerate(PLAN_TEMPLATES[task_type])
        for index, node in enumerate(nodes)
    ]


def _set_segment(plan: list[PlanStep], segment: int, status: str) -> list[PlanStep]:
    return [
        step.model_copy(update={"status": status}) if step.segment == segment else step
        for step in plan
    ]


async def supervisor(state: CaseState, deps: AgentDeps) -> Update:
    kit = NodeKit.for_state(deps, AGENT, state)
    if not kit.guard.try_step():
        return kit.finish(status="escalated")

    plan = list(state.plan)
    if not plan:
        if isinstance(state.request, QARequest):
            if is_compliance_question(state.request.question):
                # INV-01, M4-AT7: no verdict, no retrieval, no model call; guidance instead.
                return kit.finish(status="abstained", answer=compliance_refusal())
            intent = await kit.tool(
                "classify_intent", {"text": state.request.question}, ClassifyIntentResult
            )
            if intent is not None and intent.intent == "out_of_scope":
                answer = AnswerDraft(abstained=True, abstention_reason="out_of_scope")
                return kit.finish(status="abstained", answer=answer)
        plan = _set_segment(build_plan(state.task_type), 0, "running")
        return kit.finish(plan=plan, status="running")

    running = [step.segment for step in plan if step.status == "running"]
    if running:
        done_status = "escalated" if state.status == "escalated" else "done"
        plan = _set_segment(plan, running[0], done_status)
    if state.status in TERMINAL_STATUSES:
        return kit.finish(plan=plan)

    pending = sorted({step.segment for step in plan if step.status == "pending"})
    if pending:
        return kit.finish(plan=_set_segment(plan, pending[0], "running"))

    abstained = state.answer is not None and state.answer.abstained
    return kit.finish(plan=plan, status="abstained" if abstained else "completed")


_ENTRY_POINTS: dict[str, SupervisorRoute] = {
    "research": "research",
    "policy_analysis": "policy_analysis",
    "monitoring": "monitoring",
    "reporting": "reporting",
}


def route_from_supervisor(state: CaseState) -> SupervisorRoute:
    """Where the supervisor sends the run next. `"__end__"` is LangGraph's END."""
    if state.status in TERMINAL_STATUSES:
        return "__end__"
    running = [step for step in state.plan if step.status == "running"]
    if not running:
        return "__end__"
    return _ENTRY_POINTS.get(running[0].node, "__end__")
