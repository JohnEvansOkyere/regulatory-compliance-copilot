"""Report drafts: every sentence must point at finding or citation IDs (AGENTIC_DESIGN §4)."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from financial_docs_copilot.domain._base import DomainModel

ReportKind = Literal["gap", "change"]
ReportStatus = Literal["draft", "approved", "published"]


class ReportSentence(DomainModel):
    text: str = Field(min_length=1)
    finding_ids: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    change_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _traceable(self) -> Self:
        if not (self.finding_ids or self.citation_ids or self.change_ids):
            msg = "every report sentence must reference a finding, citation or change"
            raise ValueError(msg)
        return self


class ReportSection(DomainModel):
    heading: str
    sentences: list[ReportSentence] = Field(default_factory=list)


class ReportDraft(DomainModel):
    report_id: str
    kind: ReportKind
    source_id: str
    version: int = Field(default=1, ge=1)
    sections: list[ReportSection] = Field(default_factory=list)
    status: ReportStatus = "draft"
    decision_language_violations: int = Field(default=0, ge=0)
    needs_human_review: bool = False
