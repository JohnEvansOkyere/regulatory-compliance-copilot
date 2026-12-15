"""Typed arguments and results for every agent tool (AGENTIC_DESIGN §4).

Argument models never contain scope fields: tenant, principal and as-of date come from the
injected `ToolContext` (INV-13). Results carry ranks, never similarity scores (INV-09).
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from financial_docs_copilot.agents.tools.definition import ToolArgs, ToolResult
from financial_docs_copilot.domain.changes import ObligationChange
from financial_docs_copilot.domain.obligations import ObligationRef
from financial_docs_copilot.domain.policies import PolicySegmentRef

Query = Field(min_length=1, max_length=1000)
TopK = Field(default=5, ge=1, le=20)


# ---------------------------------------------------------------- supervisor


class ClassifyIntentArgs(ToolArgs):
    text: str = Query


class ClassifyIntentResult(ToolResult):
    intent: Literal["regulatory_question", "out_of_scope"]
    multi_part: bool


class DecomposeQuestionArgs(ToolArgs):
    question: str = Query


class DecomposeQuestionResult(ToolResult):
    sub_questions: list[str]


# ---------------------------------------------------------------- regulatory corpus (public)


class ProvisionHit(ToolResult):
    provision_id: str
    instrument_id: str
    version_id: str
    path: str
    heading: str | None = None
    snippet: str
    rank: int = Field(ge=1)


class SearchProvisionsArgs(ToolArgs):
    query: str = Query
    instrument_ids: list[str] = Field(default_factory=list)
    top_k: int = TopK


class SearchProvisionsResult(ToolResult):
    hits: list[ProvisionHit]
    # Set when hybrid retrieval (M3) ran: the persisted per-stage trace (INV-12).
    retrieval_trace_id: str | None = None


class ProvisionText(ToolResult):
    provision_id: str
    instrument_id: str
    version_id: str
    path: str
    heading: str | None = None
    text: str
    page: int | None = None
    char_start: int
    char_end: int


class GetProvisionArgs(ToolArgs):
    provision_id: str


class GetProvisionResult(ToolResult):
    provision: ProvisionText | None


class ProvisionSummary(ToolResult):
    provision_id: str
    path: str
    heading: str | None = None


class GetAncestorsArgs(ToolArgs):
    provision_id: str


class GetAncestorsResult(ToolResult):
    ancestors: list[ProvisionSummary]


class DefinitionHit(ToolResult):
    term: str
    provision_id: str
    text: str


class GetDefinitionArgs(ToolArgs):
    term: str = Field(min_length=1, max_length=200)
    instrument_id: str | None = None


class GetDefinitionResult(ToolResult):
    definitions: list[DefinitionHit]


class CrossReferenceTarget(ToolResult):
    raw_text: str
    to_provision_id: str | None
    resolved: bool


class FollowCrossReferenceArgs(ToolArgs):
    provision_id: str


class FollowCrossReferenceResult(ToolResult):
    targets: list[CrossReferenceTarget]


class ListObligationsArgs(ToolArgs):
    instrument_ids: list[str] = Field(default_factory=list)
    topic_tags: list[str] = Field(default_factory=list)


class ListObligationsResult(ToolResult):
    obligations: list[ObligationRef]


class GetObligationArgs(ToolArgs):
    obligation_id: str


class GetObligationResult(ToolResult):
    obligation: ObligationRef | None


# ---------------------------------------------------------------- tenant policies (private)


class PolicyHit(ToolResult):
    segment: PolicySegmentRef
    snippet: str
    rank: int = Field(ge=1)


class SearchPolicyArgs(ToolArgs):
    query: str = Query
    policy_id: str | None = None
    top_k: int = TopK


class SearchPolicyResult(ToolResult):
    hits: list[PolicyHit]


class PolicySummary(ToolResult):
    policy_id: str
    title: str
    version: str
    segment_ids: list[str]


class GetPolicyArgs(ToolArgs):
    policy_id: str


class GetPolicyResult(ToolResult):
    policy: PolicySummary | None


class GetPolicySectionArgs(ToolArgs):
    segment_id: str


class GetPolicySectionResult(ToolResult):
    segment: PolicySegmentRef | None
    text: str | None


class ThresholdComparison(ToolResult):
    quantity: str
    unit: str
    obligation_value: float | None
    policy_value: float | None
    result: Literal["meets", "stricter", "weaker", "not_comparable"]


class CompareThresholdsArgs(ToolArgs):
    obligation_id: str
    segment_id: str


class CompareThresholdsResult(ToolResult):
    comparisons: list[ThresholdComparison]


# ---------------------------------------------------------------- monitoring


class SourceUpdate(ToolResult):
    instrument_id: str
    from_version_id: str | None
    to_version_id: str
    detected_on: date


class CheckSourcesArgs(ToolArgs):
    instrument_ids: list[str] = Field(default_factory=list)


class CheckSourcesResult(ToolResult):
    updates: list[SourceUpdate]


class ProvisionChangeSummary(ToolResult):
    change_type: Literal["added", "removed", "modified", "moved", "renumbered"]
    from_provision_id: str | None
    to_provision_id: str | None


class DiffVersionsArgs(ToolArgs):
    from_version_id: str
    to_version_id: str


class DiffVersionsResult(ToolResult):
    changes: list[ProvisionChangeSummary]


class DiffObligationsArgs(ToolArgs):
    from_version_id: str
    to_version_id: str


class DiffObligationsResult(ToolResult):
    changes: list[ObligationChange]


# ---------------------------------------------------------------- reporting


class RenderReportArgs(ToolArgs):
    report_id: str
    format: Literal["markdown", "json"] = "markdown"


class RenderReportResult(ToolResult):
    artifact_id: str
    format: Literal["markdown", "json"]
