"""Evidence, citations, claims and answer drafts (INV-04, INV-05, INV-08)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.provenance import Provenance

EvidenceVerification = Literal["unverified", "verified", "removed"]
ClaimKind = Literal["regulatory_text", "interpretation"]
AnswerStatus = Literal["answered", "abstained", "clarify", "conflict"]

# The abstention reason that means "the question needs more detail" (FR-04 status `clarify`).
NEEDS_CLARIFICATION = "needs_clarification"
ConflictSource = Literal["model", "rule"]


class EvidenceItem(DomainModel):
    """A provision (or span of one) gathered as evidence, with its provenance.

    `text` is public regulatory text (INV-02). Tenant policy text never goes here.
    """

    evidence_id: str
    provenance: Provenance
    text: str
    retrieval_trace_id: str | None = None
    verification: EvidenceVerification = "unverified"


class Citation(DomainModel):
    """A quote that must be a substring of the cited evidence's text (checked by the verifier)."""

    evidence_id: str
    quote: str = Field(min_length=1)
    # Set by the citation verifier: where the quote sits in the evidence text (INV-05).
    quote_start: int | None = Field(default=None, ge=0)
    quote_end: int | None = Field(default=None, ge=0)


class Claim(DomainModel):
    """One statement with its citations (RAG_DESIGN §3).

    `kind` says whether the statement restates the regulation's words or interprets them.
    It defaults to `interpretation`, the more cautious label, so a claim never presents itself
    as the regulation's own words unless it says so (ADR-022).
    """

    claim_id: str
    statement: str = Field(min_length=1)
    citations: list[Citation] = Field(min_length=1)
    kind: ClaimKind = "interpretation"


class ConflictNote(DomainModel):
    """Claims from different in-force instruments that appear to require incompatible things.

    Neither side is assumed to prevail: the corpus already serves only the text that applies on
    the as-of date (supersession and amendments resolved, INV-06), so two in-force instruments
    that disagree go to a human (RAG_DESIGN §3)."""

    claim_ids: list[str] = Field(min_length=2)
    instrument_ids: list[str] = Field(min_length=2)
    reason: str = Field(min_length=1)
    source: ConflictSource


class AnswerDraft(DomainModel):
    """A drafted answer. Only claims that survive the citation verifier are kept.

    The fields after `needs_human_review` were added in M4 (answer contract, RAG_DESIGN §4;
    ADR-022). They all have defaults, so runs checkpointed before M4 still load.
    """

    claims: list[Claim] = Field(default_factory=list)
    abstained: bool = False
    abstention_reason: str | None = None
    needs_human_review: bool = False
    short_answer: str | None = None
    conflicts: list[ConflictNote] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    follow_up_required: bool = False

    @property
    def status(self) -> AnswerStatus:
        """Derived, never stored, so it can't disagree with `abstained` and `conflicts`."""
        if self.abstained:
            return "clarify" if self.abstention_reason == NEEDS_CLARIFICATION else "abstained"
        return "conflict" if self.conflicts else "answered"
