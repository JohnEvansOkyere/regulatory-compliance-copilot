"""Citation verifier (INV-08): exact-substring quotes against existing evidence."""

from __future__ import annotations

from financial_docs_copilot.domain.evidence import AnswerDraft, Citation, Claim, EvidenceItem
from financial_docs_copilot.domain.provenance import Provenance
from financial_docs_copilot.services.citation_verification import verify_citations

TEXT = "13. A reporting institution shall keep records for at least six years."
EVIDENCE = EvidenceItem(
    evidence_id="ev-1",
    text=TEXT,
    provenance=Provenance(
        instrument_id="i",
        version_id="v",
        provision_id="p",
        provision_path="s.13",
        char_start=0,
        char_end=len(TEXT),
    ),
)


def _claim(claim_id: str, *citations: tuple[str, str], statement: str = "s") -> Claim:
    return Claim(
        claim_id=claim_id,
        statement=statement,
        citations=[Citation(evidence_id=e, quote=q) for e, q in citations],
    )


def test_keeps_valid_drops_invalid_citations_and_claims() -> None:
    answer = AnswerDraft(
        claims=[
            _claim("ok", ("ev-1", "at least six years"), ("ev-1", "ten years")),
            _claim("bad-quote", ("ev-1", "at least five years")),
            _claim("bad-evidence", ("ev-missing", "six years")),
        ]
    )
    result = verify_citations(answer, [EVIDENCE])
    assert [c.claim_id for c in result.answer.claims] == ["ok"]
    assert [c.quote for c in result.answer.claims[0].citations] == ["at least six years"]
    assert result.removed_claim_ids == ["bad-quote", "bad-evidence"]
    assert result.evidence[0].verification == "verified"
    assert result.answer.abstained is False


def test_no_surviving_claim_abstains() -> None:
    result = verify_citations(AnswerDraft(claims=[_claim("x", ("ev-1", "nope"))]), [EVIDENCE])
    assert result.answer.abstained is True
    assert result.answer.abstention_reason == "no_verifiable_citations"
    assert result.evidence[0].verification == "unverified"


def test_removed_evidence_cannot_be_cited() -> None:
    removed = EVIDENCE.model_copy(update={"verification": "removed"})
    answer = AnswerDraft(claims=[_claim("x", ("ev-1", "six years"))])
    assert verify_citations(answer, [removed]).answer.abstained is True


def test_existing_abstention_reason_is_kept() -> None:
    answer = AnswerDraft(abstained=True, abstention_reason="out_of_scope")
    assert verify_citations(answer, []).answer.abstention_reason == "out_of_scope"


def test_fragment_quotes_cannot_support_a_claim() -> None:
    """A real but tiny quote ("years", "the") is not evidence for an invented statement."""
    answer = AnswerDraft(
        claims=[
            _claim("tiny", ("ev-1", "years")),
            _claim("article", ("ev-1", "the")),
            _claim("space", ("ev-1", " ")),
        ]
    )
    result = verify_citations(answer, [EVIDENCE])
    assert result.answer.claims == []
    assert result.answer.abstained
    assert result.evidence[0].verification == "unverified"


def test_stated_quantities_must_appear_in_the_quote() -> None:
    """Reviewer case: a real quote attached to a contradicting duration is removed."""
    answer = AnswerDraft(
        claims=[
            _claim(
                "contradicts",
                ("ev-1", "shall keep records for at least six years"),
                statement="Records may be destroyed after one year.",
            ),
            _claim(
                "matches",
                ("ev-1", "shall keep records for at least six years"),
                statement="Records must be kept for at least six years.",
            ),
        ]
    )
    result = verify_citations(answer, [EVIDENCE])
    assert [c.claim_id for c in result.answer.claims] == ["matches"]
    assert result.removed_claim_ids == ["contradicts"]


def test_surviving_citations_carry_offsets() -> None:
    quote = "at least six years"
    result = verify_citations(AnswerDraft(claims=[_claim("ok", ("ev-1", quote))]), [EVIDENCE])
    (citation,) = result.answer.claims[0].citations
    assert citation.quote_start is not None and citation.quote_end is not None
    assert TEXT[citation.quote_start : citation.quote_end] == quote


def test_an_abstaining_answer_keeps_no_claims() -> None:
    answer = AnswerDraft(
        abstained=True,
        abstention_reason="insufficient_evidence",
        claims=[_claim("ok", ("ev-1", "at least six years"))],
    )
    result = verify_citations(answer, [EVIDENCE])
    assert result.answer.claims == []
    assert result.answer.abstention_reason == "insufficient_evidence"
    assert result.evidence[0].verification == "unverified"
