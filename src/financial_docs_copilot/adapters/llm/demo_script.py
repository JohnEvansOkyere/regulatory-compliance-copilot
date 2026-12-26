"""A cycling script for `make run` demos with the mock LLM (LLM_PROVIDER=mock).

It cites the record-keeping section of the synthetic AML Directive (in the synthetic regulator
corpus) and the M1 placeholder policy segments. The composition root passes in that section's
ingested ID. For answers that depend on the question, use `LLM_PROVIDER=extractive` (offline
rules) or `anthropic` (a real model).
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


DEMO_MANIFEST_KEY = "syn-aml@2026"
DEMO_PROVISION_PATH = "Part II > s.13"


def demo_script(record_keeping_provision_id: str) -> list[ScriptEntry]:
    evidence_id = f"ev-{record_keeping_provision_id}"
    return [
        ScriptEntry(
            task="supervisor",
            prompt="supervisor/classify_intent",
            cycle=True,
            responses=[ScriptedResponse(output={"intent": "regulatory_question"})],
        ),
        ScriptEntry(
            task="supervisor",
            prompt="supervisor/standalone_question",
            cycle=True,
            responses=[ScriptedResponse(echo={"question": "question"})],
        ),
        ScriptEntry(
            task="research",
            cycle=True,
            responses=[
                ScriptedToolLoop(
                    calls=[
                        ScriptedToolCall(tool="search_provisions", args={"query": "keep records"}),
                        ScriptedToolCall(
                            tool="get_provision", args={"provision_id": record_keeping_provision_id}
                        ),
                    ],
                    final=ScriptedResponse(output={"grade": "sufficient"}),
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
                                        "evidence_id": evidence_id,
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
