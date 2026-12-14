"""Gap findings (DATA_MODEL: GapFinding). Always *suggested* until a human reviews them (INV-01)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from financial_docs_copilot.domain._base import DomainModel

Coverage = Literal["covered", "partial", "missing", "unclear"]
SuggestedRisk = Literal["low", "medium", "high"]
ReviewStatus = Literal["suggested", "accepted", "edited", "rejected"]


class GapFinding(DomainModel):
    finding_id: str
    obligation_id: str
    coverage: Coverage
    policy_segment_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    rationale: str
    # INV-09: a suggested risk always comes with its basis; it is never a confidence score.
    suggested_risk: SuggestedRisk | None = None
    risk_basis: str | None = None
    suggested_action: str | None = None
    review_status: ReviewStatus = "suggested"
    reviewer_id: str | None = None
    reviewer_reason: str | None = None
    needs_human_review: bool = False
