"""Deterministic citation verification (INV-04, INV-08).

A citation survives only if its evidence exists, wasn't removed, and its quote is an exact
substring of the evidence text. A claim survives only with at least one surviving citation. If
nothing survives, the answer abstains: the system says it doesn't know instead of guessing.

Version and as-of checks: in M1 evidence comes only from tools that already filter by the run's
as-of date; M4 adds an explicit in-force check against the resolved version here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.evidence import AnswerDraft, Claim, EvidenceItem

NO_VERIFIABLE_CITATIONS = "no_verifiable_citations"


@dataclass(frozen=True)
class VerificationResult:
    answer: AnswerDraft
    evidence: list[EvidenceItem]
    removed_claim_ids: list[str]


def verify_citations(answer: AnswerDraft, evidence: Sequence[EvidenceItem]) -> VerificationResult:
    by_id = {item.evidence_id: item for item in evidence}
    kept_claims: list[Claim] = []
    removed: list[str] = []
    cited: set[str] = set()

    for claim in answer.claims:
        citations = [
            citation
            for citation in claim.citations
            if (item := by_id.get(citation.evidence_id)) is not None
            and item.verification != "removed"
            and citation.quote in item.text
        ]
        if citations:
            kept_claims.append(claim.model_copy(update={"citations": citations}))
            cited.update(citation.evidence_id for citation in citations)
        else:
            removed.append(claim.claim_id)

    verified_evidence = [
        item.model_copy(update={"verification": "verified"}) if item.evidence_id in cited else item
        for item in evidence
    ]
    abstained = answer.abstained or not kept_claims
    reason = answer.abstention_reason
    if abstained and reason is None:
        reason = NO_VERIFIABLE_CITATIONS
    verified = answer.model_copy(
        update={"claims": kept_claims, "abstained": abstained, "abstention_reason": reason}
    )
    return VerificationResult(
        answer=verified, evidence=verified_evidence, removed_claim_ids=removed
    )
