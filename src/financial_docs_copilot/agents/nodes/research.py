"""Regulatory Research Agent (agentic: corrective retrieval loop, AGENTIC_DESIGN §4).

`qa`, in rounds that share one budget of `MAX_TOOL_ITERATIONS`:
1. a model-driven tool loop searches, opens provisions, and grades what it opened;
2. `sufficient` stops; otherwise another round starts, told what is still missing, as long as
   budget is left and the last round opened something new;
3. nothing relevant: abstain, and the drafting model is never called (M4-AT3). Otherwise a
   validated call drafts a cited answer; a `partial` grade is stated as a limitation.

Evidence is built from *tool results*, never from what the model says it found (INV-04). The
citation verifier checks the draft next.

`gap_analysis`: scopes the in-scope obligations from the register (one deterministic tool call).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import JsonValue, ValidationError

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import NodeKit, Update
from financial_docs_copilot.agents.outputs import AnswerOutput, EvidenceGrade, Grade
from financial_docs_copilot.agents.state import CaseState, GapAnalysisRequest, QARequest, Turn
from financial_docs_copilot.agents.structured import summarise_validation_error
from financial_docs_copilot.agents.tools.definition import ToolResult
from financial_docs_copilot.agents.tools.schemas import (
    GetDefinitionResult,
    GetProvisionResult,
    ListObligationsResult,
    ProvisionText,
    SearchPolicyResult,
    SearchProvisionsResult,
)
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.evidence import (
    AnswerDraft,
    Citation,
    Claim,
    ConflictNote,
    EvidenceItem,
)
from financial_docs_copilot.domain.policies import PolicySegmentRef
from financial_docs_copilot.domain.provenance import Provenance

AGENT = "research"
MAX_TOOL_ITERATIONS = 6  # AGENTIC_DESIGN §4: 6 tool iterations, shared by all rounds
MAX_ROUNDS = 3
SINGLE_SHOT_OPENED = 3

PARTIAL_EVIDENCE = (
    "The provisions found answer the question only in part. Check the regulation itself before "
    "relying on this."
)
POLICY_NOT_COMPARED = (
    "Your internal policy was searched, but this answer cites regulations only. To compare the "
    "two, run a gap analysis."
)
DECLARED_CONFLICT = "declared_by_model"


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


@dataclass
class _Gathered:
    """What the tools returned so far."""

    evidence: dict[str, EvidenceItem]
    policy: dict[str, PolicySegmentRef] = field(default_factory=dict)
    traces: dict[str, str] = field(default_factory=dict)  # provision -> search that found it

    def observe(self, tool: str, result: ToolResult) -> None:
        if isinstance(result, SearchProvisionsResult):
            if result.retrieval_trace_id is not None:
                for hit in result.hits:
                    self.traces.setdefault(hit.provision_id, result.retrieval_trace_id)
        elif isinstance(result, GetProvisionResult):
            if result.provision is not None:
                self._open(result.provision)
        elif isinstance(result, GetDefinitionResult):
            for definition in result.definitions:
                if definition.provision is not None:
                    self._open(definition.provision)
        elif isinstance(result, SearchPolicyResult):
            for policy_hit in result.hits:
                self.policy[policy_hit.segment.segment_id] = policy_hit.segment

    def _open(self, p: ProvisionText) -> None:
        key = evidence_id(p.provision_id)
        self.evidence[key] = EvidenceItem(
            evidence_id=key,
            text=p.text,
            retrieval_trace_id=self.traces.get(p.provision_id),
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

    def listed(self) -> list[JsonValue]:
        """The opened provisions as prompt input."""
        return [
            {
                "evidence_id": item.evidence_id,
                "instrument": item.provenance.instrument_id,
                "path": item.provenance.provision_path,
                "text": item.text,
            }
            for item in self.evidence.values()
        ]


@dataclass(frozen=True)
class _Stop:
    """The evidence phase ended without anything to draft from."""

    answer: AnswerDraft
    escalate: bool = False


def _budget_stop() -> _Stop:
    return _Stop(AnswerDraft(abstained=True, abstention_reason="budget_exceeded"), escalate=True)


def _invalid() -> AnswerDraft:
    return AnswerDraft(
        abstained=True, abstention_reason="invalid_model_output", needs_human_review=True
    )


async def _gather(kit: NodeKit, questions: list[str], found: _Gathered) -> Grade | _Stop:
    """The corrective loop: search, open, grade; search again while it helps."""
    iterations_left = MAX_TOOL_ITERATIONS
    missing: str | None = None
    grade: Grade = "irrelevant"
    for _ in range(MAX_ROUNDS):
        opened_before = set(found.evidence)
        inputs: dict[str, JsonValue] = {
            "questions": list(questions),
            "already_opened": found.listed(),
            "missing": missing,
        }
        loop = await kit.tool_loop(
            "research/grade_evidence",
            inputs,
            EvidenceGrade,
            max_iterations=iterations_left,
            observe=found.observe,
        )
        iterations_left -= loop.iterations
        if loop.stop_reason == "max_iterations" and not kit.out_of_budget():
            # The tool-iteration cap is part of this agent's budget (AGENTIC_DESIGN §4).
            kit.errors.append(
                SafeError(
                    code="budget_exceeded",
                    message=f"The research agent reached its {MAX_TOOL_ITERATIONS} "
                    "tool-iteration budget; the result is partial.",
                    node=AGENT,
                )
            )
        if loop.stop_reason != "final" or kit.out_of_budget():
            return _budget_stop()
        try:
            graded = EvidenceGrade.model_validate_json(loop.raw_final or "")
        except ValidationError as exc:
            retry = await kit.structured(
                EvidenceGrade,
                "research/grade_evidence",
                inputs | {"already_opened": found.listed()},
                previous_error=summarise_validation_error(exc),
            )
            if retry.budget_exceeded:
                return _budget_stop()
            if retry.value is None:
                return _Stop(_invalid())
            graded = retry.value
        grade, missing = graded.grade, graded.missing
        if grade == "sufficient" or iterations_left <= 0 or set(found.evidence) == opened_before:
            break
    return grade


async def _single_shot(kit: NodeKit, questions: list[str], found: _Gathered) -> Grade | _Stop:
    """Plain retrieve-then-generate: the comparison baseline of M4-AT9."""
    for question in questions:
        hits = await kit.tool("search_provisions", {"query": question}, SearchProvisionsResult)
        if hits is None:
            continue
        found.observe("search_provisions", hits)
        for hit in hits.hits[:SINGLE_SHOT_OPENED]:
            opened = await kit.tool(
                "get_provision", {"provision_id": hit.provision_id}, GetProvisionResult
            )
            if opened is not None:
                found.observe("get_provision", opened)
    return _budget_stop() if kit.out_of_budget() else "sufficient"


def _draft(value: AnswerOutput, instruments: dict[str, str]) -> AnswerDraft:
    """The model's output as an unverified draft."""
    if value.abstained:
        return AnswerDraft(abstained=True, abstention_reason="insufficient_evidence")
    # IDs are set by code: a model's own ID is free text that nothing checks (INV-07).
    ids = {c.claim_id: f"c{number}" for number, c in enumerate(value.claims, start=1)}
    unique = len(ids) == len(value.claims)
    claims = [
        Claim(
            claim_id=f"c{number}",
            statement=claim.statement,
            kind=claim.kind,
            citations=[Citation(evidence_id=c.evidence_id, quote=c.quote) for c in claim.citations],
        )
        for number, claim in enumerate(value.claims, start=1)
    ]
    cited = {
        c.claim_id: {
            instruments[x.evidence_id] for x in c.citations if x.evidence_id in instruments
        }
        for c in claims
    }
    conflicts = []
    for declared in value.conflicts if unique else []:
        if any(i not in ids for i in declared.claim_ids):
            continue
        claim_ids = [ids[i] for i in declared.claim_ids]
        involved = sorted(set().union(*(cited[i] for i in claim_ids)))
        if len(involved) >= 2:  # the verifier checks declared conflicts again
            conflicts.append(
                ConflictNote(
                    claim_ids=claim_ids,
                    instrument_ids=involved,
                    reason=DECLARED_CONFLICT,
                    source="model",
                )
            )
    return AnswerDraft(claims=claims, short_answer=value.short_answer, conflicts=conflicts)


async def _answer(state: CaseState, request: QARequest, deps: AgentDeps) -> Update:
    kit = NodeKit.for_state(deps, AGENT, state)
    questions = list(state.sub_questions) or [request.question]
    turns = [
        *state.conversation,
        Turn(turn_id=f"turn-{len(state.conversation) + 1}", role="user", text=request.question),
    ]
    found = _Gathered(evidence={item.evidence_id: item for item in state.evidence})
    # Notes the supervisor left (e.g. a verdict part that isn't answered).
    notes = list(state.answer.limitations) if state.answer else []
    follow_up = state.answer.follow_up_required if state.answer else False

    def done(answer: AnswerDraft, **extra: object) -> Update:
        limitations = [*notes, *answer.limitations]
        if found.policy:
            limitations.append(POLICY_NOT_COMPARED)
        answer = answer.model_copy(
            update={
                "limitations": limitations,
                "follow_up_required": follow_up
                or answer.follow_up_required
                or answer.needs_human_review,
            }
        )
        return kit.finish(
            evidence=list(found.evidence.values()),
            policy_segments=list(found.policy.values()),
            answer=answer,
            conversation=turns,
            **extra,
        )

    gather = _gather if deps.research_mode == "corrective" else _single_shot
    grade = await gather(kit, questions, found)
    if isinstance(grade, _Stop):
        return done(grade.answer, **({"status": "escalated"} if grade.escalate else {}))
    if grade == "irrelevant" or not found.evidence:
        return done(AnswerDraft(abstained=True, abstention_reason="insufficient_evidence"))

    questions_input: list[JsonValue] = list(questions)
    outcome = await kit.structured(
        AnswerOutput,
        "research/answer",
        {"questions": questions_input, "evidence": found.listed()},
    )
    if outcome.value is None:
        if outcome.budget_exceeded:
            return done(_budget_stop().answer, status="escalated")
        return done(_invalid())
    answer = _draft(
        outcome.value,
        {e.evidence_id: e.provenance.instrument_id for e in found.evidence.values()},
    )
    if grade == "partial":
        answer = answer.model_copy(
            update={"limitations": [PARTIAL_EVIDENCE], "follow_up_required": True}
        )
    return done(answer)
