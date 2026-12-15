"""M1 stub tools, backed by fixtures. Real services replace the bodies from M2 onward; the names,
argument schemas and result schemas are the contract later milestones keep.

Every tenant-private lookup uses `ctx.tenant_id`, never anything from the arguments (INV-13).
Public provisions are filtered to those in force on `ctx.as_of` (INV-06, deterministic).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date

from pydantic import BaseModel, JsonValue

from financial_docs_copilot.agents.tools.context import ToolContext, ToolDeps
from financial_docs_copilot.agents.tools.definition import ToolDefinition, tool
from financial_docs_copilot.agents.tools.schemas import (
    CheckSourcesArgs,
    CheckSourcesResult,
    ClassifyIntentArgs,
    ClassifyIntentResult,
    CompareThresholdsArgs,
    CompareThresholdsResult,
    CrossReferenceTarget,
    DecomposeQuestionArgs,
    DecomposeQuestionResult,
    DefinitionHit,
    DiffObligationsArgs,
    DiffObligationsResult,
    DiffVersionsArgs,
    DiffVersionsResult,
    FollowCrossReferenceArgs,
    FollowCrossReferenceResult,
    GetAncestorsArgs,
    GetAncestorsResult,
    GetDefinitionArgs,
    GetDefinitionResult,
    GetObligationArgs,
    GetObligationResult,
    GetPolicyArgs,
    GetPolicyResult,
    GetPolicySectionArgs,
    GetPolicySectionResult,
    GetProvisionArgs,
    GetProvisionResult,
    ListObligationsArgs,
    ListObligationsResult,
    PolicyHit,
    PolicySummary,
    ProvisionChangeSummary,
    ProvisionHit,
    ProvisionSummary,
    ProvisionText,
    RenderReportArgs,
    RenderReportResult,
    SearchPolicyArgs,
    SearchPolicyResult,
    SearchProvisionsArgs,
    SearchProvisionsResult,
    SourceUpdate,
    ThresholdComparison,
)
from financial_docs_copilot.domain.access import Role
from financial_docs_copilot.domain.changes import ObligationChange
from financial_docs_copilot.domain.obligations import ObligationRef
from financial_docs_copilot.domain.policies import PolicySegmentRef

Record = Mapping[str, JsonValue]

_WORD = re.compile(r"[a-z0-9]{3,}")


def _pick[M: BaseModel](record: Record, model: type[M], **extra: JsonValue) -> M:
    """Build `model` from the fixture fields it declares (fixtures may carry more)."""
    data = {key: record[key] for key in model.model_fields if key in record}
    data.update(extra)
    return model.model_validate(data)


def in_force(record: Record, as_of: date) -> bool:
    """`in_force_from <= as_of < in_force_to` (open-ended when `in_force_to` is null)."""
    start = record.get("in_force_from")
    end = record.get("in_force_to")
    if not isinstance(start, str) or date.fromisoformat(start) > as_of:
        return False
    return not (isinstance(end, str) and as_of >= date.fromisoformat(end))


def _rank(records: Sequence[Record], query: str, top_k: int) -> list[tuple[int, Record]]:
    """Naive keyword overlap, stable by fixture order. A stand-in for M3 hybrid retrieval."""
    terms = set(_WORD.findall(query.lower()))
    scored = []
    for position, record in enumerate(records):
        overlap = len(terms & set(_WORD.findall(str(record.get("text", "")).lower())))
        if overlap:
            scored.append((-overlap, position, record))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [(rank, record) for rank, (_, _, record) in enumerate(scored[:top_k], start=1)]


def _snippet(record: Record, limit: int = 280) -> str:
    return str(record.get("text", ""))[:limit]


def _provisions(deps: ToolDeps, ctx: ToolContext) -> list[Record]:
    return [p for p in deps.fixtures.public("provisions") if in_force(p, ctx.as_of)]


def _by_id(records: Sequence[Record], key: str, value: str) -> Record | None:
    return next((record for record in records if record.get(key) == value), None)


# ---------------------------------------------------------------- supervisor


@tool(name="classify_intent", read_only=True, min_role=Role.VIEWER)
async def classify_intent(
    args: ClassifyIntentArgs, ctx: ToolContext, deps: ToolDeps
) -> ClassifyIntentResult:
    """Classify a user request as a regulatory question or out of scope."""
    multi_part = len(re.split(r"\?\s+|\band\b", args.text)) > 1
    return ClassifyIntentResult(intent="regulatory_question", multi_part=multi_part)


@tool(name="decompose_question", read_only=True, min_role=Role.VIEWER)
async def decompose_question(
    args: DecomposeQuestionArgs, ctx: ToolContext, deps: ToolDeps
) -> DecomposeQuestionResult:
    """Split a multi-part question into self-contained sub-questions."""
    parts = [part.strip(" ?") for part in re.split(r"\?\s+", args.question) if part.strip(" ?")]
    return DecomposeQuestionResult(sub_questions=[f"{part}?" for part in parts])


# ---------------------------------------------------------------- regulatory corpus


@tool(name="search_provisions", read_only=True, min_role=Role.VIEWER)
async def search_provisions(
    args: SearchProvisionsArgs, ctx: ToolContext, deps: ToolDeps
) -> SearchProvisionsResult:
    """Search regulatory provisions in force on the run's as-of date."""
    candidates = [
        p
        for p in _provisions(deps, ctx)
        if not args.instrument_ids or p.get("instrument_id") in args.instrument_ids
    ]
    hits = [
        _pick(record, ProvisionHit, snippet=_snippet(record), rank=rank)
        for rank, record in _rank(candidates, args.query, args.top_k)
    ]
    return SearchProvisionsResult(hits=hits)


@tool(name="get_provision", read_only=True, min_role=Role.VIEWER)
async def get_provision(
    args: GetProvisionArgs, ctx: ToolContext, deps: ToolDeps
) -> GetProvisionResult:
    """Get the full text and location of one provision (if in force on the as-of date)."""
    record = _by_id(_provisions(deps, ctx), "provision_id", args.provision_id)
    return GetProvisionResult(provision=_pick(record, ProvisionText) if record else None)


@tool(name="get_ancestors", read_only=True, min_role=Role.VIEWER)
async def get_ancestors(
    args: GetAncestorsArgs, ctx: ToolContext, deps: ToolDeps
) -> GetAncestorsResult:
    """List a provision's parents, nearest first (part, section, subsection)."""
    provisions = _provisions(deps, ctx)
    ancestors: list[ProvisionSummary] = []
    current = _by_id(provisions, "provision_id", args.provision_id)
    seen: set[str] = set()
    while current is not None:
        parent_id = current.get("parent_id")
        if not isinstance(parent_id, str) or parent_id in seen:
            break
        seen.add(parent_id)
        current = _by_id(provisions, "provision_id", parent_id)
        if current is not None:
            ancestors.append(_pick(current, ProvisionSummary))
    return GetAncestorsResult(ancestors=ancestors)


@tool(name="get_definition", read_only=True, min_role=Role.VIEWER)
async def get_definition(
    args: GetDefinitionArgs, ctx: ToolContext, deps: ToolDeps
) -> GetDefinitionResult:
    """Look up the statutory definition of a term."""
    found = [
        _pick(record, DefinitionHit)
        for record in deps.fixtures.public("definitions")
        if str(record.get("term", "")).lower() == args.term.lower()
        and (args.instrument_id is None or record.get("instrument_id") == args.instrument_id)
    ]
    return GetDefinitionResult(definitions=found)


@tool(name="follow_cross_reference", read_only=True, min_role=Role.VIEWER)
async def follow_cross_reference(
    args: FollowCrossReferenceArgs, ctx: ToolContext, deps: ToolDeps
) -> FollowCrossReferenceResult:
    """Resolve the cross-references made by a provision."""
    targets = [
        _pick(record, CrossReferenceTarget)
        for record in deps.fixtures.public("cross_references")
        if record.get("from_provision_id") == args.provision_id
    ]
    return FollowCrossReferenceResult(targets=targets)


@tool(name="list_obligations", read_only=True, min_role=Role.VIEWER)
async def list_obligations(
    args: ListObligationsArgs, ctx: ToolContext, deps: ToolDeps
) -> ListObligationsResult:
    """List verified register obligations in force on the run's as-of date, optionally filtered
    by instrument or topic. Unverified (`suggested`) and rejected obligations are never listed."""
    in_force_provisions = {
        p.get("provision_id")
        for p in deps.fixtures.public("provisions")
        if in_force(p, ctx.as_of)  # INV-06: deterministic
    }
    obligations = [ObligationRef.model_validate(r) for r in deps.fixtures.public("obligations")]
    selected = [
        o
        for o in obligations
        if o.status == "verified"
        and o.provision_id in in_force_provisions
        and (not args.instrument_ids or o.provenance.instrument_id in args.instrument_ids)
        and (not args.topic_tags or set(args.topic_tags) & set(o.topic_tags))
    ]
    return ListObligationsResult(obligations=selected)


@tool(name="get_obligation", read_only=True, min_role=Role.VIEWER)
async def get_obligation(
    args: GetObligationArgs, ctx: ToolContext, deps: ToolDeps
) -> GetObligationResult:
    """Get one obligation from the register."""
    record = _by_id(deps.fixtures.public("obligations"), "obligation_id", args.obligation_id)
    return GetObligationResult(obligation=ObligationRef.model_validate(record) if record else None)


# ---------------------------------------------------------------- tenant policies


def _segments(deps: ToolDeps, ctx: ToolContext) -> Sequence[Record]:
    return deps.fixtures.tenant("policy_segments", ctx.tenant_id)


@tool(name="search_policy", read_only=True, min_role=Role.ANALYST)
async def search_policy(
    args: SearchPolicyArgs, ctx: ToolContext, deps: ToolDeps
) -> SearchPolicyResult:
    """Search the calling tenant's internal policy segments."""
    candidates = [
        s
        for s in _segments(deps, ctx)
        if args.policy_id is None or s.get("policy_id") == args.policy_id
    ]
    hits = [
        PolicyHit(segment=_pick(record, PolicySegmentRef), snippet=_snippet(record), rank=rank)
        for rank, record in _rank(candidates, args.query, args.top_k)
    ]
    return SearchPolicyResult(hits=hits)


@tool(name="get_policy", read_only=True, min_role=Role.ANALYST)
async def get_policy(args: GetPolicyArgs, ctx: ToolContext, deps: ToolDeps) -> GetPolicyResult:
    """Get a summary of one of the calling tenant's policies."""
    record = _by_id(deps.fixtures.tenant("policies", ctx.tenant_id), "policy_id", args.policy_id)
    return GetPolicyResult(policy=_pick(record, PolicySummary) if record else None)


@tool(name="get_policy_section", read_only=True, min_role=Role.ANALYST)
async def get_policy_section(
    args: GetPolicySectionArgs, ctx: ToolContext, deps: ToolDeps
) -> GetPolicySectionResult:
    """Get one segment of the calling tenant's policy, with its text."""
    record = _by_id(_segments(deps, ctx), "segment_id", args.segment_id)
    if record is None:
        return GetPolicySectionResult(segment=None, text=None)
    return GetPolicySectionResult(
        segment=_pick(record, PolicySegmentRef), text=str(record.get("text", ""))
    )


@tool(name="compare_thresholds", read_only=True, min_role=Role.ANALYST)
async def compare_thresholds(
    args: CompareThresholdsArgs, ctx: ToolContext, deps: ToolDeps
) -> CompareThresholdsResult:
    """Compare numeric thresholds and deadlines in an obligation and a policy segment."""
    comparisons = [
        _pick(record, ThresholdComparison)
        for record in deps.fixtures.tenant("threshold_comparisons", ctx.tenant_id)
        if record.get("obligation_id") == args.obligation_id
        and record.get("segment_id") == args.segment_id
    ]
    return CompareThresholdsResult(comparisons=comparisons)


# ---------------------------------------------------------------- monitoring


@tool(name="check_sources", read_only=True, min_role=Role.ANALYST)
async def check_sources(
    args: CheckSourcesArgs, ctx: ToolContext, deps: ToolDeps
) -> CheckSourcesResult:
    """List new or changed instrument versions detected at the registered sources."""
    updates = [
        _pick(record, SourceUpdate)
        for record in deps.fixtures.public("source_updates")
        if not args.instrument_ids or record.get("instrument_id") in args.instrument_ids
    ]
    return CheckSourcesResult(updates=updates)


def _pair(record: Record, from_id: str, to_id: str) -> bool:
    return record.get("from_version_id") == from_id and record.get("to_version_id") == to_id


@tool(name="diff_versions", read_only=True, min_role=Role.ANALYST)
async def diff_versions(
    args: DiffVersionsArgs, ctx: ToolContext, deps: ToolDeps
) -> DiffVersionsResult:
    """Align two versions of an instrument and list the provision changes."""
    changes = [
        _pick(record, ProvisionChangeSummary)
        for record in deps.fixtures.public("provision_diffs")
        if _pair(record, args.from_version_id, args.to_version_id)
    ]
    return DiffVersionsResult(changes=changes)


@tool(name="diff_obligations", read_only=True, min_role=Role.ANALYST)
async def diff_obligations(
    args: DiffObligationsArgs, ctx: ToolContext, deps: ToolDeps
) -> DiffObligationsResult:
    """List obligation changes between two versions of an instrument."""
    changes = [
        _pick(record, ObligationChange)
        for record in deps.fixtures.public("obligation_diffs")
        if _pair(record, args.from_version_id, args.to_version_id)
    ]
    return DiffObligationsResult(changes=changes)


# ---------------------------------------------------------------- reporting


@tool(name="render_report", read_only=True, min_role=Role.ANALYST)
async def render_report(
    args: RenderReportArgs, ctx: ToolContext, deps: ToolDeps
) -> RenderReportResult:
    """Render a drafted report from approved state into a document (a preview, not a publish)."""
    return RenderReportResult(artifact_id=f"render-{args.report_id}", format=args.format)


ALL_TOOLS: tuple[ToolDefinition, ...] = (
    classify_intent,
    decompose_question,
    search_provisions,
    get_provision,
    get_ancestors,
    get_definition,
    follow_cross_reference,
    list_obligations,
    get_obligation,
    search_policy,
    get_policy,
    get_policy_section,
    compare_thresholds,
    check_sources,
    diff_versions,
    diff_obligations,
    render_report,
)


def tool_catalog() -> dict[str, ToolDefinition]:
    return {definition.name: definition for definition in ALL_TOOLS}
