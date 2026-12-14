"""A cycling script for `make run` demos with the mock LLM (LLM_PROVIDER=mock).

It only makes sense with the synthetic M1 fixtures (`tests/fixtures/m1`): it cites their
provisions and policy segments. Real model behaviour arrives with M4.
"""

from __future__ import annotations

from financial_docs_copilot.adapters.llm.scripted_mock import (
    ScriptedResponse,
    ScriptedToolCall,
    ScriptedToolLoop,
    ScriptEntry,
)


def _assessment(coverage: str, segments: list[str], rationale: str) -> ScriptedResponse:
    return ScriptedResponse(
        output={
            "coverage": coverage,
            "rationale": rationale,
            "policy_segment_ids": segments,
            "suggested_action": None if coverage == "covered" else "Review and update the policy.",
        }
    )


def demo_script() -> list[ScriptEntry]:
    return [
        ScriptEntry(
            task="research",
            cycle=True,
            responses=[
                ScriptedToolLoop(
                    calls=[
                        ScriptedToolCall(tool="search_provisions", args={"query": "keep records"}),
                        ScriptedToolCall(
                            tool="get_provision", args={"provision_id": "syn-aml-v2-s13"}
                        ),
                    ],
                    final=ScriptedResponse(output={"sufficient": True}),
                ),
                ScriptedResponse(
                    output={
                        "claims": [
                            {
                                "claim_id": "c1",
                                "statement": "Customer identification records must be kept for "
                                "at least six years after the relationship ends (demo answer).",
                                "citations": [
                                    {
                                        "evidence_id": "ev-syn-aml-v2-s13",
                                        "quote": "at least six years after the business "
                                        "relationship ends",
                                    }
                                ],
                            }
                        ]
                    }
                ),
            ],
        ),
        ScriptEntry(
            task="policy_analysis",
            cycle=True,
            responses=[ScriptedResponse(output={"segments": []})],
        ),
        ScriptEntry(
            task="gap_analysis",
            cycle=True,
            responses=[_assessment("unclear", [], "Demo assessment: needs a reviewer.")],
        ),
        ScriptEntry(
            task="gap_analysis",
            when={"obligation_id": "obl-cdd-verify"},
            cycle=True,
            responses=[_assessment("covered", ["seg-a-identity"], "Policy 2.1 requires it.")],
        ),
        ScriptEntry(
            task="gap_analysis",
            when={"obligation_id": "obl-records-6y"},
            cycle=True,
            responses=[_assessment("covered", ["seg-a-records"], "Policy 4.2 sets retention.")],
        ),
        ScriptEntry(
            task="gap_analysis",
            when={"obligation_id": "obl-str-24h"},
            cycle=True,
            responses=[_assessment("missing", [], "No section covers STR timing.")],
        ),
        ScriptEntry(
            task="monitoring",
            cycle=True,
            responses=[
                ScriptedResponse(
                    output={
                        "tasks": [
                            {
                                "source_id": "chg-records",
                                "title": "Update record retention to six years",
                                "description": "Amend the retention section to the new minimum.",
                                "owner_department": "Compliance",
                            }
                        ]
                    }
                )
            ],
        ),
        ScriptEntry(
            task="reporting",
            cycle=True,
            responses=[ScriptedResponse(output={"sentences": []})],
        ),
    ]
