"""Evidence, citations, claims and answer drafts (INV-04, INV-05, INV-08)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.provenance import Provenance

EvidenceVerification = Literal["unverified", "verified", "removed"]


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
    claim_id: str
    statement: str = Field(min_length=1)
    citations: list[Citation] = Field(min_length=1)


class AnswerDraft(DomainModel):
    """A drafted answer. Only claims that survive the citation verifier are kept."""

    claims: list[Claim] = Field(default_factory=list)
    abstained: bool = False
    abstention_reason: str | None = None
    needs_human_review: bool = False
