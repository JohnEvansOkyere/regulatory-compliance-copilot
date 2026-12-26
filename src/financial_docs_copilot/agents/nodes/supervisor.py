"""Supervisor: classify, plan, route, decide completion (workflow mode, AGENTIC_DESIGN §4).

For a question (`qa`) it first works out what is being asked, in this order:
1. compliance guard, by code: a request for a verdict is refused before any model call; a mixed
   question keeps only its answerable part (INV-01, M4-AT7);
2. follow-up rewriting, if there is a conversation (M4-AT8);
3. intent, then splitting of a multi-part question.
The guard runs again on every text a model produced, so rewording can't turn a verdict question
into an answerable one. Output that is still invalid after one retry goes to a human (INV-07).

The plan is a fixed template per task type, split into *segments*. The supervisor starts a
segment; the graph's edges carry it; control returns to the supervisor at its end. Each visit
costs one routing step from the supervisor's budget (10 per run).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.history import condense
from financial_docs_copilot.agents.nodes.common import TERMINAL_STATUSES, NodeKit, Update
from financial_docs_copilot.agents.outputs import (
    DecompositionOutput,
    IntentOutput,
    StandaloneOutput,
)
from financial_docs_copilot.agents.state import (
    CaseState,
    PlanNode,
    PlanStep,
    QARequest,
    TaskType,
)
from financial_docs_copilot.agents.structured import StructuredOutcome
from financial_docs_copilot.domain.evidence import NEEDS_CLARIFICATION, AnswerDraft
from financial_docs_copilot.services.compliance_guard import (
    VERDICT_PART_LEFT_OUT,
    answerable_part,
    compliance_refusal,
    is_compliance_question,
)
from financial_docs_copilot.services.decision_language import answer_assertion_violations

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


CLARIFY_TEXT = (
    "I can't tell which rule or subject this question is about. Please name the topic or the "
    "regulation, for example: how long must customer identification records be kept?"
)


def _refuse() -> Update:
    return {"status": "abstained", "answer": compliance_refusal()}


def _stop[T: BaseModel](outcome: StructuredOutcome[T]) -> Update:
    """A model call gave nothing usable: out of budget, or invalid twice (INV-07)."""
    if outcome.budget_exceeded:
        answer = AnswerDraft(abstained=True, abstention_reason="budget_exceeded")
        return {"status": "escalated", "answer": answer}
    return _invalid()


def _invalid() -> Update:
    answer = AnswerDraft(
        abstained=True,
        abstention_reason="invalid_model_output",
        needs_human_review=True,
        follow_up_required=True,
    )
    return {"status": "abstained", "answer": answer}


def _adds_verdict(original: str, rewritten: str) -> bool:
    """A rewritten question is shown to the user, so it may not state a verdict (INV-01) that
    the user's own words didn't contain."""
    return bool(answer_assertion_violations(rewritten)) and not answer_assertion_violations(
        original
    )


async def _understand(kit: NodeKit, state: CaseState, request: QARequest) -> Update:
    """The question(s) research should work on. An update with a `status` ends the run here."""
    question = request.question
    left_out = False
    if is_compliance_question(question):
        remaining = answerable_part(question)
        if remaining is None:
            return _refuse()
        question, left_out = remaining, True

    if state.conversation:
        rewritten = await kit.structured(
            StandaloneOutput,
            "supervisor/standalone_question",
            {"history": condense(state.conversation), "question": question},
        )
        if rewritten.value is None:
            return _stop(rewritten)
        if is_compliance_question(rewritten.value.question):
            return _refuse()
        if _adds_verdict(question, rewritten.value.question):
            return _invalid()
        question = rewritten.value.question

    intent = await kit.structured(
        IntentOutput, "supervisor/classify_intent", {"question": question}
    )
    if intent.value is None:
        return _stop(intent)
    if intent.value.intent == "compliance_verdict":
        return _refuse()
    if intent.value.intent == "out_of_scope":
        answer = AnswerDraft(abstained=True, abstention_reason="out_of_scope")
        return {"status": "abstained", "answer": answer}
    if intent.value.intent == "unclear":
        answer = AnswerDraft(
            abstained=True, abstention_reason=NEEDS_CLARIFICATION, short_answer=CLARIFY_TEXT
        )
        return {"status": "abstained", "answer": answer}

    parts = [question]
    if intent.value.multi_part:
        split = await kit.structured(
            DecompositionOutput, "supervisor/decompose_question", {"question": question}
        )
        if split.value is None:
            return _stop(split)
        parts = [p for p in split.value.sub_questions if not is_compliance_question(p)]
        if any(_adds_verdict(question, p) for p in parts):
            return _invalid()
        left_out = left_out or len(parts) < len(split.value.sub_questions)
        if not parts:
            return _refuse()

    update: Update = {"sub_questions": parts}
    if left_out:
        # Research builds the answer on top of this, so the note reaches the reader.
        update["answer"] = AnswerDraft(limitations=[VERDICT_PART_LEFT_OUT], follow_up_required=True)
    return update


async def supervisor(state: CaseState, deps: AgentDeps) -> Update:
    kit = NodeKit.for_state(deps, AGENT, state)
    if not kit.guard.try_step():
        return kit.finish(status="escalated")

    plan = list(state.plan)
    if not plan:
        understood: Update = {}
        if isinstance(state.request, QARequest):
            understood = await _understand(kit, state, state.request)
            if "status" in understood:
                return kit.finish(**understood)
        plan = _set_segment(build_plan(state.task_type), 0, "running")
        return kit.finish(plan=plan, status="running", **understood)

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
