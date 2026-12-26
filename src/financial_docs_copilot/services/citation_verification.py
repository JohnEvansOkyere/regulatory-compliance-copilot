"""Deterministic citation verification (INV-04, INV-05, INV-08; RAG_DESIGN §3).

A citation survives only if:
- its evidence exists, wasn't removed, and was gathered by a tool in this run (it is in the
  evidence list; the model can't add evidence);
- its evidence is **current**: the caller re-read the provision on the run's as-of date and got
  the same provision, version and text (`current_ids`). Evidence carried over from an earlier
  turn asked about another date, or whose provision has since been amended, fails here;
- its quote appears in the evidence text, ignoring only differences in whitespace (a PDF line
  break inside a quoted sentence). Case, punctuation and every word must match exactly;
- its quote doesn't touch instruction-like text planted in the provision (`injection`, INV-03);
- the quote is substantial (at least `MIN_QUOTE_WORDS` words and `MIN_QUOTE_CHARS` characters),
  so a fragment like "the" or "years" can't stand behind an invented statement.

A claim survives only with at least one surviving citation, only if every quantity it states (a
duration, a percentage, an amount) is stated in one of its surviving quotes ("6 years" and "six
years" are the same), only if every section number and full date it states is in a surviving
quote or the cited provision's path, and only if it doesn't state anybody's compliance status as
a fact (INV-01). If nothing survives, or the model itself abstained, the answer abstains with no
claims.

Surviving citations get `quote_start`/`quote_end`: offsets of the quote within the evidence
text, mapped back from the whitespace-normalised match so they slice the original text exactly
(INV-05).

The short answer is a summary of the claims, so it is kept only if every claim survived and it
passes the same quantity, reference and assertion rules; an abstaining answer never has one.
Conflicts are then checked among the surviving claims (`answer_conflicts`).

Limits: whether a quote *supports* a statement beyond its figures and references (entailment)
is not decided here, and a `regulatory_text` claim isn't checked to be verbatim. Hyphenation
across a line break ("obli-\\ngation") is not undone, so such a quote fails.
"""

from __future__ import annotations

import re
from collections.abc import Sequence, Set
from dataclasses import dataclass
from datetime import date, datetime

from financial_docs_copilot.domain.evidence import AnswerDraft, Citation, Claim, EvidenceItem
from financial_docs_copilot.services.answer_conflicts import detect_conflicts
from financial_docs_copilot.services.decision_language import answer_assertion_violations
from financial_docs_copilot.services.injection import tainted_from
from financial_docs_copilot.services.quantities import parsed_quantities

NO_VERIFIABLE_CITATIONS = "no_verifiable_citations"
MIN_QUOTE_WORDS = 3
MIN_QUOTE_CHARS = 12

__all__ = [
    "MIN_QUOTE_CHARS",
    "MIN_QUOTE_WORDS",
    "NO_VERIFIABLE_CITATIONS",
    "VerificationResult",
    "locate_quote",
    "verify_citations",
]


@dataclass(frozen=True)
class VerificationResult:
    answer: AnswerDraft
    evidence: list[EvidenceItem]
    removed_claim_ids: list[str]
    stale_evidence_ids: list[str]


def _collapse(text: str) -> tuple[str, list[int]]:
    """`text` with every whitespace run as one space, and for each kept character its index in
    `text`. Leading and trailing whitespace is dropped."""
    out: list[str] = []
    index: list[int] = []
    pending_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            pending_space = bool(out)
            continue
        if pending_space:
            out.append(" ")
            index.append(i - 1)
            pending_space = False
        out.append(ch)
        index.append(i)
    return "".join(out), index


def locate_quote(quote: str, text: str) -> tuple[int, int] | None:
    """Where `quote` sits in `text`, ignoring whitespace differences only: the start offset of
    its first character and the end offset just past its last, in `text`'s own indexing."""
    needle = " ".join(quote.split())
    if not needle:
        return None
    haystack, index = _collapse(text)
    start = haystack.find(needle)
    if start < 0:
        return None
    return index[start], index[start + len(needle) - 1] + 1


def _substantial(quote: str) -> bool:
    return len(quote.split()) >= MIN_QUOTE_WORDS and len(quote.strip()) >= MIN_QUOTE_CHARS


def _verify(citation: Citation, item: EvidenceItem | None, current: bool) -> Citation | None:
    if item is None or item.verification == "removed" or not current:
        return None
    if not _substantial(citation.quote):
        return None
    span = locate_quote(citation.quote, item.text)
    if span is None:
        return None
    tainted = tainted_from(item.text)
    if tainted is not None and span[1] > tainted:
        return None
    return citation.model_copy(update={"quote_start": span[0], "quote_end": span[1]})


def _joined(citations: Sequence[Citation]) -> str:
    # Separated, so a number ending one quote can't join a unit starting the next.
    return " | ".join(c.quote for c in citations)


_REFERENCE = re.compile(
    r"\b(?:sections?|sec\.?|ss?\.|paragraphs?|paras?\.?|regulations?|articles?|clauses?|rules?)"
    r"\s*(\d+[a-z]?(?:\.\d+)*)",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d+[a-z]?(?:\.\d+)*", re.IGNORECASE)
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_DATE = re.compile(
    rf"\b(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})\b"
    rf"|\b(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m1>{_MONTHS}),?\s+(?P<y1>\d{{4}})\b"
    rf"|\b(?P<m2>{_MONTHS})\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y2>\d{{4}})\b",
    re.IGNORECASE,
)


def _dates(text: str) -> set[date | str]:
    """Full dates in `text`. One that doesn't exist stays as written, so it matches nothing else."""
    out: set[date | str] = set()
    for m in _DATE.finditer(text):
        day, month, year = m["d1"] or m["d2"], m["m1"] or m["m2"], m["y1"] or m["y2"]
        try:
            out.add(
                date.fromisoformat(m["iso"])
                if m["iso"]
                else datetime.strptime(f"{day} {month} {year}", "%d %B %Y").date()  # noqa: DTZ007
            )
        except ValueError:
            out.add(m.group(0))
    return out


def _supported(text: str, quoted: str, paths: str) -> bool:
    """Every quantity, date and section number in `text` is in `quoted` (a section number may
    also be in `paths`, the cited provisions' own places), and `text` asserts no compliance
    status."""
    if answer_assertion_violations(text):
        return False
    known = {n.lower() for n in _NUMBER.findall(f"{quoted} {paths}")}
    return (
        parsed_quantities(text) <= parsed_quantities(quoted)
        and _dates(text) <= _dates(quoted)
        and {n.lower() for n in _REFERENCE.findall(text)} <= known
    )


def verify_citations(
    answer: AnswerDraft, evidence: Sequence[EvidenceItem], *, current_ids: Set[str]
) -> VerificationResult:
    """Keep only verifiable claims. `current_ids` are the evidence IDs the caller re-read on the
    as-of date and found unchanged; there is no default, so a caller can't skip the check."""
    by_id = {item.evidence_id: item for item in evidence}
    kept_claims: list[Claim] = []
    removed: list[str] = []
    cited: set[str] = set()

    def paths(citations: Sequence[Citation]) -> str:
        return " | ".join(by_id[c.evidence_id].provenance.provision_path for c in citations)

    for claim in answer.claims:
        if answer.abstained:  # an abstaining answer carries no claims
            removed.append(claim.claim_id)
            continue
        citations = [
            checked
            for citation in claim.citations
            if (
                checked := _verify(
                    citation,
                    by_id.get(citation.evidence_id),
                    citation.evidence_id in current_ids,
                )
            )
            is not None
        ]
        quoted = _joined(citations)
        if citations and _supported(claim.statement, quoted, paths(citations)):
            kept_claims.append(claim.model_copy(update={"citations": citations}))
            cited.update(citation.evidence_id for citation in citations)
        else:
            removed.append(claim.claim_id)

    verified_evidence = [
        item.model_copy(update={"verification": "verified"}) if item.evidence_id in cited else item
        for item in evidence
    ]
    stale = sorted(
        {
            c.evidence_id
            for claim in answer.claims
            for c in claim.citations
            if c.evidence_id in by_id and c.evidence_id not in current_ids
        }
    )
    abstained = answer.abstained or not kept_claims
    reason = answer.abstention_reason
    if abstained and reason is None:
        reason = NO_VERIFIABLE_CITATIONS
    kept_citations = [c for claim in kept_claims for c in claim.citations]
    short = answer.short_answer
    if short is not None and (
        abstained
        or removed
        or not _supported(short, _joined(kept_citations), paths(kept_citations))
    ):
        short = None
    conflicts = [] if abstained else detect_conflicts(kept_claims, by_id, answer.conflicts)
    verified = answer.model_copy(
        update={
            "claims": kept_claims,
            "abstained": abstained,
            "abstention_reason": reason,
            "short_answer": short,
            "conflicts": conflicts,
        }
    )
    return VerificationResult(
        answer=verified,
        evidence=verified_evidence,
        removed_claim_ids=removed,
        stale_evidence_ids=stale,
    )
