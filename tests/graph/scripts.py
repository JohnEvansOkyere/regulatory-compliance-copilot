"""Scripted model behaviour for each task type (synthetic AML Directive + M1 placeholder data)."""

from __future__ import annotations

from financial_docs_copilot.adapters.llm.scripted_mock import (
    ScriptedResponse,
    ScriptedToolCall,
    ScriptedToolLoop,
    ScriptEntry,
)
from unit.agents.support import EV_S13, S13

QUOTE = "at least six years after the business relationship ends"

RESEARCH_LOOP = ScriptedToolLoop(
    calls=[
        ScriptedToolCall(tool="search_provisions", args={"query": "keep customer records years"}),
        ScriptedToolCall(tool="get_provision", args={"provision_id": S13}),
    ],
    final=ScriptedResponse(output={"grade": "sufficient"}),
)

RESEARCH_ANSWER = ScriptedResponse(
    output={
        "claims": [
            {
                "claim_id": "c1",
                "statement": "Customer identification records must be kept for at least six "
                "years after the relationship ends.",
                "citations": [{"evidence_id": EV_S13, "quote": QUOTE}],
            },
            {
                "claim_id": "c2",
                "statement": "Records may be destroyed after one year.",
                "citations": [{"evidence_id": EV_S13, "quote": "destroyed after one year"}],
            },
        ]
    }
)


INTENT = ScriptEntry(
    task="supervisor",
    prompt="supervisor/classify_intent",
    cycle=True,
    responses=[ScriptedResponse(output={"intent": "regulatory_question"})],
)


def qa_script(loop: ScriptedToolLoop = RESEARCH_LOOP) -> list[ScriptEntry]:
    return [ScriptEntry(task="research", responses=[loop, RESEARCH_ANSWER])]


def assessment(coverage: str, segments: list[str], rationale: str) -> ScriptedResponse:
    return ScriptedResponse(
        output={
            "coverage": coverage,
            "rationale": rationale,
            "policy_segment_ids": segments,
            "suggested_action": None if coverage == "covered" else "Update the policy.",
        }
    )


def gap_script(
    records: list[ScriptedResponse] | None = None,
) -> list[ScriptEntry]:
    return [
        ScriptEntry(
            task="policy_analysis",
            responses=[
                ScriptedResponse(
                    output={"segments": [{"segment_id": "seg-a-identity", "topic_tags": ["kyc"]}]}
                )
            ],
        ),
        ScriptEntry(
            task="gap_analysis",
            when={"obligation_id": "obl-cdd-verify"},
            responses=[assessment("covered", ["seg-a-identity"], "Policy 2.1 requires it.")],
        ),
        ScriptEntry(
            task="gap_analysis",
            when={"obligation_id": "obl-records-6y"},
            responses=records
            or [assessment("covered", ["seg-a-records"], "Policy 4.2 sets a retention period.")],
        ),
        ScriptEntry(
            task="gap_analysis",
            when={"obligation_id": "obl-str-24h"},
            responses=[assessment("missing", [], "No policy section covers STR timing.")],
        ),
    ]


def change_script() -> list[ScriptEntry]:
    return [
        ScriptEntry(
            task="monitoring",
            responses=[
                ScriptedResponse(
                    output={
                        "tasks": [
                            {
                                "source_id": "chg-records",
                                "title": "Update record retention to six years",
                                "description": "Amend policy section 4.2 to the new minimum.",
                                "owner_department": "Compliance",
                            },
                            {
                                "source_id": "chg-invented",
                                "title": "Invented task",
                                "description": "Refers to a change that does not exist.",
                            },
                        ]
                    }
                )
            ],
        )
    ]


def report_script() -> list[ScriptEntry]:
    return [
        ScriptEntry(
            task="reporting",
            responses=[
                ScriptedResponse(
                    output={
                        "sentences": [
                            {
                                "text": "One obligation shows a suggested partial gap.",
                                "finding_ids": ["finding-obl-records-6y"],
                            },
                            {
                                "text": "The institution is fully compliant with record keeping.",
                                "finding_ids": ["finding-obl-records-6y"],
                            },
                            {"text": "An unsupported sentence.", "finding_ids": ["finding-x"]},
                        ]
                    }
                )
            ],
        )
    ]
