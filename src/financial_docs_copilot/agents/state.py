"""`CaseState`: the one typed state every agent reads and writes (AGENTIC_DESIGN §3, ADR-004).

Frozen at M1. Changing a field, adding an agent, or changing a node's mode needs an ADR.

Fields that several nodes, or several parallel `Send` branches, can update in the same step carry
a reducer (`Annotated[..., reducer]`). LangGraph uses it to merge updates instead of failing or
letting one branch's value overwrite another's:
- `findings`, `approvals`, `evidence`, ...: upsert by ID, so a re-review replaces, never duplicates.
- `errors`: append.
- `budget`: nodes return *usage deltas*; the reducer adds them to the running total.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Annotated, Literal, Self, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from financial_docs_copilot.domain.access import Principal
from financial_docs_copilot.domain.approvals import ApprovalRecord, InterruptKind
from financial_docs_copilot.domain.changes import ObligationChange, RemediationTaskDraft
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.evidence import AnswerDraft, EvidenceItem
from financial_docs_copilot.domain.findings import GapFinding
from financial_docs_copilot.domain.obligations import ObligationRef
from financial_docs_copilot.domain.policies import PolicySegmentRef
from financial_docs_copilot.domain.reports import ReportDraft
from financial_docs_copilot.domain.runs import RunStatus

GRAPH_VERSION = "1.1.0"

TaskType = Literal["qa", "gap_analysis", "change_analysis", "report"]
AgentName = Literal[
    "supervisor",
    "research",
    "policy_analysis",
    "gap_analysis",
    "monitoring",
    "reporting",
    "citation_verifier",
]
AGENT_NAMES: tuple[str, ...] = get_args(AgentName)
PlanNode = AgentName | InterruptKind

# Set once when a run starts, from the authenticated request. Nodes may never change them
# (INV-03, INV-13). The graph slice enforces this on every node update.
IMMUTABLE_FIELDS: frozenset[str] = frozenset(
    {"run_id", "tenant_id", "principal", "task_type", "request", "as_of"}
)


class _StateModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------- requests


class QARequest(_StateModel):
    kind: Literal["qa"] = "qa"
    question: str = Field(min_length=1, max_length=4000)
    # Added in M4 (ADR-025): the caller may limit the search to these instruments.
    instrument_ids: list[str] = Field(default_factory=list, max_length=50)


class GapScope(_StateModel):
    instrument_ids: list[str] = Field(default_factory=list)
    topic_tags: list[str] = Field(default_factory=list)


class GapAnalysisRequest(_StateModel):
    kind: Literal["gap_analysis"] = "gap_analysis"
    policy_id: str
    scope: GapScope = Field(default_factory=GapScope)


class ChangeAnalysisRequest(_StateModel):
    kind: Literal["change_analysis"] = "change_analysis"
    from_version_id: str
    to_version_id: str
    policy_ids: list[str] = Field(default_factory=list)


class ReportRequest(_StateModel):
    kind: Literal["report"] = "report"
    report_kind: Literal["gap", "change"]
    source_run_id: str


TaskRequest = Annotated[
    QARequest | GapAnalysisRequest | ChangeAnalysisRequest | ReportRequest,
    Field(discriminator="kind"),
]


# ---------------------------------------------------------------- plan, conversation, budget


class PlanStep(_StateModel):
    """One step of the supervisor's plan. Steps are grouped into segments: the supervisor starts a
    segment, the graph's edges run it, and control returns to the supervisor at its end."""

    step_id: str
    segment: int = Field(ge=0)
    node: PlanNode
    status: Literal["pending", "running", "done", "skipped", "escalated"] = "pending"
    item_id: str | None = None


class Turn(_StateModel):
    turn_id: str
    role: Literal["user", "assistant"]
    text: str
    claim_ids: list[str] = Field(default_factory=list)


class AgentUsage(_StateModel):
    steps: int = Field(default=0, ge=0)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd_micros: int = Field(default=0, ge=0)
    elapsed_ms: int = Field(default=0, ge=0)

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    def __add__(self, other: AgentUsage) -> AgentUsage:
        return AgentUsage(
            steps=self.steps + other.steps,
            tokens_in=self.tokens_in + other.tokens_in,
            tokens_out=self.tokens_out + other.tokens_out,
            cost_usd_micros=self.cost_usd_micros + other.cost_usd_micros,
            elapsed_ms=self.elapsed_ms + other.elapsed_ms,
        )


class BudgetUsage(_StateModel):
    """Usage per agent. In node updates this is a *delta*; in state it is the running total."""

    per_agent: dict[str, AgentUsage] = Field(default_factory=dict)

    @property
    def total(self) -> AgentUsage:
        total = AgentUsage()
        for usage in self.per_agent.values():
            total = total + usage
        return total

    def for_agent(self, agent: str) -> AgentUsage:
        return self.per_agent.get(agent, AgentUsage())

    def plus(self, other: BudgetUsage) -> BudgetUsage:
        merged = dict(self.per_agent)
        for agent, usage in other.per_agent.items():
            merged[agent] = merged.get(agent, AgentUsage()) + usage
        return BudgetUsage(per_agent=merged)


# ---------------------------------------------------------------- reducers


def _upsert_by[T: BaseModel](key: str) -> Callable[[list[T], list[T]], list[T]]:
    """Reducer: items in `right` replace items in `left` with the same `key`; new ones append.
    Order is stable (first appearance)."""

    def reduce(left: list[T], right: list[T]) -> list[T]:
        merged: dict[object, T] = {getattr(item, key): item for item in left}
        for item in right:
            merged[getattr(item, key)] = item
        return list(merged.values())

    reduce.__name__ = f"upsert_by_{key}"
    return reduce


def append_errors(left: list[SafeError], right: list[SafeError]) -> list[SafeError]:
    return [*left, *right]


def add_usage(left: BudgetUsage, right: BudgetUsage) -> BudgetUsage:
    return left.plus(right)


# ---------------------------------------------------------------- the state


class CaseState(BaseModel):
    """Not frozen: LangGraph builds new instances from updates. Nodes return partial updates."""

    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    tenant_id: str
    principal: Principal  # injected from the authenticated caller, read-only
    task_type: TaskType
    request: TaskRequest
    as_of: date
    plan: list[PlanStep] = Field(default_factory=list)
    conversation: list[Turn] = Field(default_factory=list)
    # Added in M4 (ADR-025): the self-contained question(s) research works on. Set by the
    # supervisor; empty means the request's own question.
    sub_questions: list[str] = Field(default_factory=list)
    evidence: Annotated[list[EvidenceItem], _upsert_by("evidence_id")] = Field(default_factory=list)
    obligations: Annotated[list[ObligationRef], _upsert_by("obligation_id")] = Field(
        default_factory=list
    )
    policy_segments: Annotated[list[PolicySegmentRef], _upsert_by("segment_id")] = Field(
        default_factory=list
    )
    findings: Annotated[list[GapFinding], _upsert_by("finding_id")] = Field(default_factory=list)
    changes: Annotated[list[ObligationChange], _upsert_by("change_id")] = Field(
        default_factory=list
    )
    draft_tasks: Annotated[list[RemediationTaskDraft], _upsert_by("draft_id")] = Field(
        default_factory=list
    )
    answer: AnswerDraft | None = None
    report: ReportDraft | None = None
    approvals: Annotated[list[ApprovalRecord], _upsert_by("approval_id")] = Field(
        default_factory=list
    )
    budget: Annotated[BudgetUsage, add_usage] = Field(default_factory=BudgetUsage)
    status: RunStatus = "running"
    errors: Annotated[list[SafeError], append_errors] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent_scope(self) -> Self:
        if self.request.kind != self.task_type:
            msg = "request kind must match task_type"
            raise ValueError(msg)
        if self.principal.tenant_id != self.tenant_id:
            msg = "principal must belong to the run's tenant"
            raise ValueError(msg)
        return self


__all__ = [
    "AGENT_NAMES",
    "GRAPH_VERSION",
    "IMMUTABLE_FIELDS",
    "AgentName",
    "AgentUsage",
    "BudgetUsage",
    "CaseState",
    "ChangeAnalysisRequest",
    "GapAnalysisRequest",
    "GapScope",
    "PlanNode",
    "PlanStep",
    "QARequest",
    "ReportRequest",
    "RunStatus",
    "TaskRequest",
    "TaskType",
    "Turn",
    "add_usage",
    "append_errors",
]
