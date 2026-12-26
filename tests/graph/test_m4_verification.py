"""M4 slice 1 on the real graph: compliance questions, stale evidence, wrapped quotes."""

from __future__ import annotations

from datetime import date

import pytest

from financial_docs_copilot.adapters.llm.scripted_mock import (
    ScriptedResponse,
    ScriptedToolCall,
    ScriptedToolLoop,
    ScriptEntry,
)
from financial_docs_copilot.agents.state import QARequest
from financial_docs_copilot.domain.evidence import EvidenceItem
from financial_docs_copilot.domain.provenance import Provenance
from financial_docs_copilot.services.compliance_guard import COMPLIANCE_QUESTION
from graph.harness import initial_state, make_harness
from unit.agents.support import AML_V1, IDS, corpus_reader

pytestmark = [pytest.mark.anyio, pytest.mark.graph]

S13_V1 = IDS.provision("syn-aml@2024", "Part II > s.13")  # superseded by v2 before AS_OF
EV_V1 = f"ev-{S13_V1}"
V1_QUOTE = "keep records of customer identification for at least five years"  # wraps in the PDF


async def test_m4_at7_compliance_question_gets_guidance_without_retrieval_or_model() -> None:
    h = make_harness([])
    trajectory = await h.start(
        initial_state(QARequest(question="Are we compliant with the AML record-keeping rules?"))
    )
    assert trajectory == ["supervisor"]
    state = await h.state()
    assert state.status == "abstained"
    assert state.answer is not None
    assert state.answer.abstention_reason == COMPLIANCE_QUESTION
    assert state.answer.claims == []
    assert state.answer.short_answer is not None
    assert "gap analysis" in state.answer.short_answer
    assert h.llm.calls == []  # no model call
    assert [s.tool_name for s in h.recorder.steps if s.tool_name] == []  # no tool call
    assert state.evidence == []


async def _v1_evidence() -> EvidenceItem:
    view = await corpus_reader().provision(S13_V1, date(2025, 1, 1))
    assert view is not None and view.version_id == AML_V1
    return EvidenceItem(
        evidence_id=EV_V1,
        text=view.text,
        provenance=Provenance(
            instrument_id=view.instrument_id,
            version_id=view.version_id,
            provision_id=view.provision_id,
            provision_path=view.path,
            page=view.page,
            char_start=view.char_start,
            char_end=view.char_end,
        ),
    )


def _cite_v1_script(loop: ScriptedToolLoop) -> list[ScriptEntry]:
    answer = ScriptedResponse(
        output={
            "claims": [
                {
                    "claim_id": "c1",
                    "statement": "Customer identification records must be kept for at least "
                    "five years.",
                    "citations": [{"evidence_id": EV_V1, "quote": V1_QUOTE}],
                }
            ]
        }
    )
    return [ScriptEntry(task="research", responses=[loop, answer])]


async def test_m4_at1_evidence_not_in_force_at_as_of_cannot_be_cited() -> None:
    """Evidence carried over from an earlier turn (gathered for 2025) is re-read on the run's
    as-of date. v1 no longer applies, so its quote can't support a claim, even though the quote
    is genuine text of v1."""
    evidence = await _v1_evidence()
    assert V1_QUOTE not in evidence.text  # the PDF wraps the sentence
    loop = ScriptedToolLoop(calls=[], final=ScriptedResponse(output={"grade": "sufficient"}))
    h = make_harness(_cite_v1_script(loop))
    await h.start(initial_state(QARequest(question="How long?"), evidence=[evidence]))
    state = await h.state()
    assert state.status == "abstained"
    assert state.answer is not None
    assert state.answer.abstention_reason == "no_verifiable_citations"


async def test_wrapped_quote_verifies_when_the_provision_is_in_force() -> None:
    """The same wrapped quote, on a date when v1 applies, verifies with exact offsets."""
    loop = ScriptedToolLoop(
        calls=[ScriptedToolCall(tool="get_provision", args={"provision_id": S13_V1})],
        final=ScriptedResponse(output={"grade": "sufficient"}),
    )
    h = make_harness(_cite_v1_script(loop))
    await h.start(initial_state(QARequest(question="How long?"), as_of=date(2025, 1, 1)))
    state = await h.state()
    assert state.status == "completed"
    assert state.answer is not None and state.answer.status == "answered"
    (claim,) = state.answer.claims
    (citation,) = claim.citations
    (item,) = state.evidence
    assert citation.quote_start is not None and citation.quote_end is not None
    sliced = item.text[citation.quote_start : citation.quote_end]
    assert "\n" in sliced and " ".join(sliced.split()) == V1_QUOTE
