"""What the supervisor and research models may return (INV-07).

These are deliberately narrower than the domain models. Anything code decides or checks later
isn't here, so a model can't set it: quote offsets, instrument IDs of a conflict, limitations,
review flags. Free text that no check covers isn't accepted either; reasons are fixed codes.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from financial_docs_copilot.domain.evidence import ClaimKind

Intent = Literal["regulatory_question", "compliance_verdict", "unclear", "out_of_scope"]
Grade = Literal["sufficient", "partial", "irrelevant"]

MAX_SUB_QUESTIONS = 4


class _Output(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class IntentOutput(_Output):
    intent: Intent
    multi_part: bool = False


class DecompositionOutput(_Output):
    sub_questions: list[str] = Field(min_length=1, max_length=MAX_SUB_QUESTIONS)


class StandaloneOutput(_Output):
    question: str = Field(min_length=1, max_length=4000)


class EvidenceGrade(_Output):
    """The tool loop's final message. `missing` only steers the next search round."""

    grade: Grade
    missing: str | None = Field(default=None, max_length=1000)


class DraftCitation(_Output):
    evidence_id: str
    quote: str = Field(min_length=1)


class DraftClaim(_Output):
    claim_id: str = Field(min_length=1, max_length=40)
    statement: str = Field(min_length=1)
    kind: ClaimKind = "interpretation"
    citations: list[DraftCitation] = Field(min_length=1)


class DraftConflict(_Output):
    claim_ids: list[str] = Field(min_length=2)


class AnswerOutput(_Output):
    claims: list[DraftClaim]
    short_answer: str | None = None
    conflicts: list[DraftConflict] = Field(default_factory=list)
    abstained: bool = False
