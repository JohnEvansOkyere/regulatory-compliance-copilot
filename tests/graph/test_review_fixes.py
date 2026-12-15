"""Regression tests for the M1 close-out reviews (security + RAG/eval findings)."""

from __future__ import annotations

from datetime import date

import pytest

from financial_docs_copilot.adapters.llm.scripted_mock import ScriptedResponse, ScriptEntry
from financial_docs_copilot.agents.state import (
    ChangeAnalysisRequest,
    GapAnalysisRequest,
    ReportRequest,
)
from financial_docs_copilot.domain.changes import RemediationTaskDraft
from financial_docs_copilot.domain.evidence import EvidenceItem
from financial_docs_copilot.domain.findings import GapFinding
from financial_docs_copilot.domain.provenance import Provenance
from graph.harness import INTERRUPTED, initial_state, make_harness
from graph.scripts import assessment, gap_script
from unit.agents.support import AML_V1, AML_V2, S13

pytestmark = [pytest.mark.anyio, pytest.mark.graph]


async def test_covered_without_any_real_policy_segment_becomes_unclear() -> None:
    """RAG review #5: a 'covered' claim whose cited segments are all invented is unsupported."""
    script = gap_script(records=[assessment("covered", ["seg-invented"], "Trust me.")])
    h = make_harness(script)
    await h.start(initial_state(GapAnalysisRequest(policy_id="pol-a-aml")))
    state = await h.state()
    finding = next(f for f in state.findings if f.obligation_id == "obl-records-6y")
    assert finding.coverage != "covered"
    assert finding.policy_segment_ids == []
    assert finding.needs_human_review
    assert all(f.evidence_ids == [] for f in state.findings)  # no invented evidence IDs


async def test_gap_run_before_the_obligations_take_effect_assesses_nothing() -> None:
    """RAG review #3: obligations from a version not yet in force are not assessed."""
    h = make_harness(gap_script())
    state = initial_state(GapAnalysisRequest(policy_id="pol-a-aml"))
    await h.start(state.model_copy(update={"as_of": date(2025, 6, 30)}))
    final = await h.state()
    assert final.obligations == []
    assert final.findings == []


async def test_drafted_task_with_verdict_language_is_flagged() -> None:
    """Security review #2: model-drafted task text goes through the decision-language guard."""
    script = [
        ScriptEntry(
            task="monitoring",
            responses=[
                ScriptedResponse(
                    output={
                        "tasks": [
                            {
                                "source_id": "chg-records",
                                "title": "Bank is fully compliant with s.12; no action",
                                "description": "Nothing to do.",
                            }
                        ]
                    }
                )
            ],
        )
    ]
    h = make_harness(script)
    request = ChangeAnalysisRequest(from_version_id=AML_V1, to_version_id=AML_V2)
    await h.start(initial_state(request))
    (draft,) = (await h.state()).draft_tasks
    assert draft.needs_human_review


def _summary(*sentences: dict[str, object]) -> list[ScriptEntry]:
    return [
        ScriptEntry(
            task="reporting",
            responses=[ScriptedResponse(output={"sentences": list(sentences)})],
        )
    ]


async def test_report_body_sentences_are_guarded() -> None:
    """Security review #2: an approved task's verdict-like title never reaches the report."""
    task = RemediationTaskDraft(
        draft_id="task-chg-records-1",
        source="obligation_change",
        source_id="chg-records",
        title="Bank is fully compliant with s.12; no action",
        description="Nothing to do.",
        status="approved",
    )
    clean = task.model_copy(
        update={"draft_id": "task-chg-records-2", "title": "Update record retention to six years"}
    )
    h = make_harness(_summary())
    request = ReportRequest(report_kind="change", source_run_id="run-source")
    trajectory = await h.start(initial_state(request, draft_tasks=[task, clean]))
    report = (await h.state()).report
    assert report is not None
    texts = [s.text for sec in report.sections for s in sec.sentences]
    assert any("Update record retention" in t for t in texts)
    assert all("compliant" not in t for t in texts)
    assert report.decision_language_violations >= 1
    assert report.needs_human_review
    assert trajectory[-1] in (INTERRUPTED, "supervisor")


def _evidence(evidence_id: str, verification: str) -> EvidenceItem:
    return EvidenceItem.model_validate(
        {
            "evidence_id": evidence_id,
            "text": "A reporting institution shall keep records for six years.",
            "verification": verification,
            "provenance": Provenance(
                instrument_id="syn-aml",
                version_id=AML_V2,
                provision_id=S13,
                provision_path="s.13",
                char_start=0,
                char_end=57,
            ),
        }
    )


async def test_report_cites_only_verified_evidence() -> None:
    """RAG review #7: unverified evidence can't back a summary sentence."""
    finding = GapFinding(
        finding_id="finding-obl-records-6y",
        obligation_id="obl-records-6y",
        coverage="partial",
        rationale="r",
        review_status="accepted",
    )
    h = make_harness(
        _summary(
            {"text": "Backed by unverified evidence.", "citation_ids": ["ev-unverified"]},
            {"text": "Backed by verified evidence.", "citation_ids": ["ev-verified"]},
        )
    )
    request = ReportRequest(report_kind="gap", source_run_id="run-source")
    state = initial_state(
        request,
        findings=[finding],
        evidence=[_evidence("ev-unverified", "unverified"), _evidence("ev-verified", "verified")],
    )
    await h.start(state)
    report = (await h.state()).report
    assert report is not None
    summary = report.sections[0]
    assert [s.text for s in summary.sentences] == ["Backed by verified evidence."]
    assert report.needs_human_review
