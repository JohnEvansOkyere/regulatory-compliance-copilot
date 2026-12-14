"""Checkpoint serialization is strict and complete (ADR-012)."""

from __future__ import annotations

import logging

import pytest
from pydantic import BaseModel

from financial_docs_copilot.agents.checkpointing import checkpoint_serializer, checkpoint_types
from financial_docs_copilot.agents.state import CaseState, GapAnalysisRequest
from financial_docs_copilot.domain.approvals import ApprovalRecord
from financial_docs_copilot.domain.evidence import AnswerDraft, Citation, Claim
from financial_docs_copilot.domain.findings import GapFinding
from financial_docs_copilot.domain.reports import ReportDraft, ReportSection, ReportSentence
from graph.harness import OFFICER, initial_state
from unit.agents.support import RUN_ID


class NotAllowed(BaseModel):
    value: int = 1


def _full_state() -> CaseState:
    from datetime import UTC, datetime

    from financial_docs_copilot.agents.nodes.supervisor import build_plan

    return initial_state(
        GapAnalysisRequest(policy_id="pol-a-aml"),
        plan=build_plan("gap_analysis"),
        findings=[GapFinding(finding_id="f", obligation_id="o", coverage="partial", rationale="r")],
        answer=AnswerDraft(
            claims=[
                Claim(
                    claim_id="c",
                    statement="s",
                    citations=[Citation(evidence_id="e", quote="q")],
                )
            ]
        ),
        report=ReportDraft(
            report_id="r",
            kind="gap",
            source_id=RUN_ID,
            sections=[
                ReportSection(heading="h", sentences=[ReportSentence(text="t", finding_ids=["f"])])
            ],
        ),
        approvals=[
            ApprovalRecord(
                approval_id="a",
                interrupt="review_findings",
                decision="approve",
                approver_id=OFFICER.user_id,
                approver_role=OFFICER.role,
                decided_at=datetime(2026, 6, 30, tzinfo=UTC),
            )
        ],
    )


def test_state_round_trips_without_unregistered_type_warnings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    serde = checkpoint_serializer()
    state = _full_state()
    with caplog.at_level(logging.WARNING):
        restored = serde.loads_typed(serde.dumps_typed(state))
    assert restored == state
    assert "unregistered" not in caplog.text


def test_unlisted_types_are_not_reconstructed() -> None:
    serde = checkpoint_serializer()
    restored = serde.loads_typed(serde.dumps_typed(NotAllowed()))
    assert not isinstance(restored, NotAllowed)


def test_allow_list_is_limited_to_our_package() -> None:
    modules = {module for module, _ in checkpoint_types()}
    assert all(m.startswith("financial_docs_copilot.") for m in modules)
