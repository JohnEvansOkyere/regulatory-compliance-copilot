"""Policy Analysis Agent (workflow, AGENTIC_DESIGN §4).

Find the policy, retrieve candidate policy segments for each in-scope obligation, and tag topics
with one bounded LLM call. State keeps segment *references* only; policy text stays behind
tenant-scoped tools (INV-13, INV-15).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, JsonValue

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import NodeKit, Update
from financial_docs_copilot.agents.state import CaseState, GapAnalysisRequest
from financial_docs_copilot.agents.tools.schemas import GetPolicyResult, SearchPolicyResult
from financial_docs_copilot.domain.errors import SafeError
from financial_docs_copilot.domain.policies import PolicySegmentRef

AGENT = "policy_analysis"
CANDIDATES_PER_OBLIGATION = 3


class SegmentTag(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segment_id: str
    topic_tags: list[str]


class SegmentTags(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segments: list[SegmentTag]


async def policy_analysis(state: CaseState, deps: AgentDeps) -> Update:
    if not isinstance(state.request, GapAnalysisRequest):
        return {}
    request = state.request
    kit = NodeKit.for_state(deps, AGENT, state)

    policy = await kit.tool("get_policy", {"policy_id": request.policy_id}, GetPolicyResult)
    if policy is None or policy.policy is None:
        if kit.out_of_budget():
            return kit.finish(status="escalated")
        kit.errors.append(
            SafeError(code="policy_not_found", message="The policy was not found.", node=AGENT)
        )
        return kit.finish(status="failed")

    segments: dict[str, PolicySegmentRef] = {}
    for obligation in state.obligations:
        found = await kit.tool(
            "search_policy",
            {
                "query": obligation.action,
                "policy_id": request.policy_id,
                "top_k": CANDIDATES_PER_OBLIGATION,
            },
            SearchPolicyResult,
        )
        if kit.out_of_budget():
            return kit.finish(policy_segments=list(segments.values()), status="escalated")
        for hit in found.hits if found else []:
            current = segments.get(hit.segment.segment_id, hit.segment)
            candidates = [*current.candidate_for_obligation_ids, obligation.obligation_id]
            segments[current.segment_id] = current.model_copy(
                update={"candidate_for_obligation_ids": sorted(set(candidates))}
            )

    if segments:
        inputs: dict[str, JsonValue] = {
            "segments": [
                {"segment_id": s.segment_id, "heading": s.heading} for s in segments.values()
            ]
        }
        tagged = await kit.structured(SegmentTags, "policy_analysis/segment_policy", inputs)
        if tagged.value is not None:
            for tag in tagged.value.segments:
                if tag.segment_id in segments:  # ignore IDs the model invented (INV-04)
                    segments[tag.segment_id] = segments[tag.segment_id].model_copy(
                        update={"topic_tags": sorted(set(tag.topic_tags))}
                    )
        elif tagged.needs_human_review:
            kit.errors.append(
                SafeError(
                    code="topic_tagging_invalid",
                    message="Topic tagging output was invalid; segments are untagged.",
                    node=AGENT,
                )
            )
    status = "escalated" if kit.out_of_budget() else state.status
    return kit.finish(policy_segments=list(segments.values()), status=status)
