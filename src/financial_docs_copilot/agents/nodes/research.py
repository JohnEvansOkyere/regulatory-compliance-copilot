"""Regulatory Research Agent (agentic: corrective retrieval loop, AGENTIC_DESIGN §4).

- `qa`: a model-driven tool loop gathers evidence, then a validated call drafts a cited answer.
  Evidence is built from *tool results* (`get_provision`), never from what the model says it found
  (INV-04). The citation verifier checks the draft next.
- `gap_analysis`: scopes the in-scope obligations from the register (one deterministic tool call).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import NodeKit, Update
from financial_docs_copilot.agents.state import CaseState, GapAnalysisRequest, QARequest, Turn
from financial_docs_copilot.agents.tools.definition import ToolResult
from financial_docs_copilot.agents.tools.schemas import GetProvisionResult, ListObligationsResult
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.evidence import AnswerDraft, Claim, EvidenceItem
from financial_docs_copilot.domain.provenance import Provenance

AGENT = "research"
MAX_TOOL_ITERATIONS = 6  # AGENTIC_DESIGN §4: 6 tool iterations


class EvidenceGrade(BaseModel):
    """The tool loop's final output: is the gathered evidence sufficient to answer?"""

    model_config = ConfigDict(extra="forbid")
    sufficient: bool


class AnswerOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claims: list[Claim]
    abstained: bool = False
    abstention_reason: str | None = None


def evidence_id(provision_id: str) -> str:
    return f"ev-{provision_id}"


async def research(state: CaseState, deps: AgentDeps) -> Update:
    if isinstance(state.request, GapAnalysisRequest):
        return await _scope_obligations(state, state.request, deps)
    if isinstance(state.request, QARequest):
        return await _answer(state, state.request, deps)
    return {}


async def _scope_obligations(
    state: CaseState, request: GapAnalysisRequest, deps: AgentDeps
) -> Update:
    kit = NodeKit.for_state(deps, AGENT, state)
    args: dict[str, JsonValue] = {
        "instrument_ids": list(request.scope.instrument_ids),
        "topic_tags": list(request.scope.topic_tags),
    }
    result = await kit.tool("list_obligations", args, ListObligationsResult)
    if kit.out_of_budget():
        return kit.finish(status="escalated")
    return kit.finish(obligations=result.obligations if result else [])


async def _answer(state: CaseState, request: QARequest, deps: AgentDeps) -> Update:
    kit = NodeKit.for_state(deps, AGENT, state)
    turns = [
        *state.conversation,
        Turn(turn_id=f"turn-{len(state.conversation) + 1}", role="user", text=request.question),
    ]
    collected: dict[str, EvidenceItem] = {item.evidence_id: item for item in state.evidence}

    def observe(tool: str, result: ToolResult) -> None:
        if isinstance(result, GetProvisionResult) and result.provision is not None:
            p = result.provision
            collected[evidence_id(p.provision_id)] = EvidenceItem(
                evidence_id=evidence_id(p.provision_id),
                text=p.text,
                provenance=Provenance(
                    instrument_id=p.instrument_id,
                    version_id=p.version_id,
                    provision_id=p.provision_id,
                    provision_path=p.path,
                    page=p.page,
                    char_start=p.char_start,
                    char_end=p.char_end,
                ),
            )

    loop = await kit.tool_loop(
        "research/grade_evidence",
        {"question": request.question},
        EvidenceGrade,
        max_iterations=MAX_TOOL_ITERATIONS,
        observe=observe,
    )
    evidence = list(collected.values())

    def done(answer: AnswerDraft, **extra: object) -> Update:
        return kit.finish(evidence=evidence, answer=answer, conversation=turns, **extra)

    if loop.stop_reason == "max_iterations" and not kit.out_of_budget():
        # The tool-iteration cap is part of this agent's budget (AGENTIC_DESIGN §4).
        kit.errors.append(
            SafeError(
                code="budget_exceeded",
                message=f"The research agent reached its {MAX_TOOL_ITERATIONS} tool-iteration "
                "budget; the result is partial.",
                node=AGENT,
            )
        )
    if loop.stop_reason != "final" or kit.out_of_budget():
        answer = AnswerDraft(abstained=True, abstention_reason="budget_exceeded")
        return done(answer, status="escalated")
    try:
        grade = EvidenceGrade.model_validate_json(loop.raw_final or "")
    except ValidationError:
        answer = AnswerDraft(
            abstained=True, abstention_reason="invalid_model_output", needs_human_review=True
        )
        return done(answer)
    if not grade.sufficient or not evidence:
        return done(AnswerDraft(abstained=True, abstention_reason="insufficient_evidence"))

    outcome = await kit.structured(
        AnswerOutput,
        "research/answer",
        {
            "question": request.question,
            "evidence": [{"evidence_id": e.evidence_id, "text": e.text} for e in evidence],
        },
    )
    if outcome.value is None:
        if outcome.budget_exceeded:
            answer = AnswerDraft(abstained=True, abstention_reason="budget_exceeded")
            return done(answer, status="escalated")
        answer = AnswerDraft(
            abstained=True, abstention_reason="invalid_model_output", needs_human_review=True
        )
        return done(answer)
    value = outcome.value
    return done(
        AnswerDraft(
            claims=value.claims,
            abstained=value.abstained,
            abstention_reason=value.abstention_reason,
        )
    )
