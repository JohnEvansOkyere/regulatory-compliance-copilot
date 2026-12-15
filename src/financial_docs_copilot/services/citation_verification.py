"""Deterministic citation verification (INV-04, INV-05, INV-08).

A citation survives only if:
- its evidence exists and wasn't removed;
- its quote is an exact substring of the evidence text;
- the quote is substantial (at least `MIN_QUOTE_WORDS` words and `MIN_QUOTE_CHARS` characters),
  so a fragment like "the" or "years" can't stand behind an invented statement.

A claim survives only with at least one surviving citation, and only if every quantity it states
(a duration like "six years", a percentage, a cedi amount) appears in one of its surviving
quotes. If nothing survives, or the model itself abstained, the answer abstains with no claims.

Surviving citations get `quote_start`/`quote_end`: character offsets of the quote within the
evidence text (INV-05).

Limits: whether a quote *supports* a statement beyond its quantities is not decided here. M4
adds an entailment check, and in-force checks against the resolved version. In M1, evidence
comes only from tools that already filter by the run's as-of date.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.evidence import AnswerDraft, Citation, Claim, EvidenceItem

NO_VERIFIABLE_CITATIONS = "no_verifiable_citations"
MIN_QUOTE_WORDS = 3
MIN_QUOTE_CHARS = 12

_NUMBER = (
    r"(?:\d+(?:[.,]\d+)*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"fifteen|twenty|thirty|forty|forty-eight|fifty|sixty|seventy-two|ninety|hundred)"
)
_QUANTITY = re.compile(
    rf"\b{_NUMBER}[\s-]*(?:years?|months?|weeks?|days?|hours?|minutes?|%|percent|per\s+cent)"
    rf"|(?:ghs|gh¢|¢)\s*\d[\d,.]*"
    rf"|\b\d[\d,.]*\s*(?:cedis?|ghs)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VerificationResult:
    answer: AnswerDraft
    evidence: list[EvidenceItem]
    removed_claim_ids: list[str]


def _squash(text: str) -> str:
    return " ".join(text.lower().replace("-", " ").split())


def quantities(text: str) -> set[str]:
    """Durations, percentages and cedi amounts stated in `text`, normalised."""
    return {_squash(m.group(0)) for m in _QUANTITY.finditer(text)}


def _substantial(quote: str) -> bool:
    return len(quote.split()) >= MIN_QUOTE_WORDS and len(quote.strip()) >= MIN_QUOTE_CHARS


def _verify(citation: Citation, item: EvidenceItem | None) -> Citation | None:
    if item is None or item.verification == "removed" or not _substantial(citation.quote):
        return None
    start = item.text.find(citation.quote)
    if start < 0:
        return None
    return citation.model_copy(
        update={"quote_start": start, "quote_end": start + len(citation.quote)}
    )


def verify_citations(answer: AnswerDraft, evidence: Sequence[EvidenceItem]) -> VerificationResult:
    by_id = {item.evidence_id: item for item in evidence}
    kept_claims: list[Claim] = []
    removed: list[str] = []
    cited: set[str] = set()

    for claim in answer.claims:
        if answer.abstained:  # an abstaining answer carries no claims
            removed.append(claim.claim_id)
            continue
        citations = [
            checked
            for citation in claim.citations
            if (checked := _verify(citation, by_id.get(citation.evidence_id))) is not None
        ]
        quoted = _squash(" ".join(c.quote for c in citations))
        unsupported = {q for q in quantities(claim.statement) if q not in quoted}
        if citations and not unsupported:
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
