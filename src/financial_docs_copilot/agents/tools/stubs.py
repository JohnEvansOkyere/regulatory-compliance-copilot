"""Agent tools. The regulatory-corpus tools (search, provision, ancestors, definitions,
cross-references) read the ingested corpus through `CorpusReader` (M2). The rest are still M1
stubs backed by placeholder fixtures until their milestones; the names, argument schemas and
result schemas are the contract later milestones keep.

Every tenant-private lookup uses `ctx.tenant_id`, never anything from the arguments (INV-13).
Public provisions are filtered to those in force on `ctx.as_of` (INV-06, deterministic).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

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
from financial_docs_copilot.domain.retrieval import RetrievalRequest

Record = Mapping[str, JsonValue]

_WORD = re.compile(r"[a-z0-9]{3,}")


def _pick[M: BaseModel](record: Record, model: type[M], **extra: JsonValue) -> M:
    """Build `model` from the fixture fields it declares (fixtures may carry more)."""
    data = {key: record[key] for key in model.model_fields if key in record}
    data.update(extra)
    return model.model_validate(data)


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
    if deps.retrieval is not None:
        # Scope (as-of, tenant) comes from the run context, never from the model (INV-13).
        result = await deps.retrieval.search(
            RetrievalRequest(
                query=args.query,
                as_of=ctx.as_of,
                tenant_id=ctx.tenant_id,
                instrument_ids=tuple(args.instrument_ids),
                config=deps.retrieval.default_config(top_k=args.top_k),
            )
        )
        return SearchProvisionsResult(
            hits=[
                ProvisionHit(
                    provision_id=h.evidence.provenance.provision_id,
                    instrument_id=h.evidence.provenance.instrument_id,
                    version_id=h.evidence.provenance.version_id,
                    path=h.evidence.provenance.provision_path,
                    heading=h.heading,
                    snippet=h.evidence.text[:280],
                    rank=h.rank,
                )
                for h in result.hits
            ],
            retrieval_trace_id=result.trace.trace_id,
        )
    found = await deps.corpus.search(args.query, args.instrument_ids, args.top_k, ctx.as_of)
    hits = [
        ProvisionHit(
            provision_id=h.provision.provision_id,
            instrument_id=h.provision.instrument_id,
            version_id=h.provision.version_id,
            path=h.provision.path,
            heading=h.provision.heading,
            snippet=h.provision.text[:280],
            rank=h.rank,
        )
        for h in found
    ]
    return SearchProvisionsResult(hits=hits)


@tool(name="get_provision", read_only=True, min_role=Role.VIEWER)
async def get_provision(
    args: GetProvisionArgs, ctx: ToolContext, deps: ToolDeps
) -> GetProvisionResult:
    """Get the full text and location of one provision (if in force on the as-of date)."""
    view = await deps.corpus.provision(args.provision_id, ctx.as_of)
    if view is None:
        return GetProvisionResult(provision=None)
    return GetProvisionResult(
        provision=ProvisionText(
            provision_id=view.provision_id,
            instrument_id=view.instrument_id,
            version_id=view.version_id,
            path=view.path,
            heading=view.heading,
            text=view.text,
            page=view.page,
            char_start=view.char_start,
            char_end=view.char_end,
        )
    )


@tool(name="get_ancestors", read_only=True, min_role=Role.VIEWER)
async def get_ancestors(
    args: GetAncestorsArgs, ctx: ToolContext, deps: ToolDeps
) -> GetAncestorsResult:
    """List a provision's parents, nearest first (part, section, subsection)."""
    found = await deps.corpus.ancestors(args.provision_id, ctx.as_of)
    return GetAncestorsResult(
        ancestors=[
            ProvisionSummary(provision_id=a.provision_id, path=a.path, heading=a.heading)
            for a in found
        ]
    )


@tool(name="get_definition", read_only=True, min_role=Role.VIEWER)
async def get_definition(
    args: GetDefinitionArgs, ctx: ToolContext, deps: ToolDeps
) -> GetDefinitionResult:
    """Look up the statutory definition of a term."""
    found = await deps.corpus.definitions(args.term, args.instrument_id, ctx.as_of)
    return GetDefinitionResult(
        definitions=[
            DefinitionHit(term=d.term, provision_id=d.provision_id, text=d.text) for d in found
        ]
    )


@tool(name="follow_cross_reference", read_only=True, min_role=Role.VIEWER)
async def follow_cross_reference(
    args: FollowCrossReferenceArgs, ctx: ToolContext, deps: ToolDeps
) -> FollowCrossReferenceResult:
    """Resolve the cross-references made by a provision."""
    found = await deps.corpus.cross_references(args.provision_id, ctx.as_of)
    return FollowCrossReferenceResult(
        targets=[
            CrossReferenceTarget(
                raw_text=r.raw_text, to_provision_id=r.to_provision_id, resolved=r.resolved
            )
            for r in found
        ]
    )


@tool(name="list_obligations", read_only=True, min_role=Role.VIEWER)
async def list_obligations(
    args: ListObligationsArgs, ctx: ToolContext, deps: ToolDeps
) -> ListObligationsResult:
    """List verified register obligations in force on the run's as-of date, optionally filtered
    by instrument or topic. Unverified (`suggested`) and rejected obligations are never listed."""
    obligations = [ObligationRef.model_validate(r) for r in deps.fixtures.public("obligations")]
    candidates = [
        o
        for o in obligations
        if o.status == "verified"
        and (not args.instrument_ids or o.provenance.instrument_id in args.instrument_ids)
        and (not args.topic_tags or set(args.topic_tags) & set(o.topic_tags))
    ]
    selected = [  # in force on the as-of date, decided by the corpus (INV-06: deterministic)
        o for o in candidates if await deps.corpus.provision(o.provision_id, ctx.as_of) is not None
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
