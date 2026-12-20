"""Conflict detection between verified claims (RAG_DESIGN §3; M4-AT5).

Two instruments in force on the same date can require incompatible things. The corpus serves
only text that applies on the as-of date, with supersession and amendments already resolved
(INV-06), so when two in-force instruments disagree neither is assumed to prevail: the answer is
marked `conflict`, both sides stay cited, and a human decides.

Two sources, both checked here in code:

* **model**: the drafting model may declare a conflict between claims. It is kept only if every
  claim it names survived verification and the claims cite at least two different instruments.
  The instrument IDs are taken from the evidence, never from the model.
* **rule**: two surviving claims citing *disjoint* instruments, stating the same kind of quantity
  (a duration, a percentage, a cedi amount) with different values, on the same subject (most
  content words of the shorter statement appear in the other).

The rule is a deterministic floor, not a complete detector: it misses conflicts that aren't
about a number, and quantities in different units ("12 months", "one year") aren't compared.
A false alarm sends an answer to a human; it never removes a claim.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from itertools import combinations

from financial_docs_copilot.domain.evidence import Claim, ConflictNote, EvidenceItem
from financial_docs_copilot.services.quantities import Quantity, parsed_quantities

RULE_REASON = "different_quantities_same_subject"
MIN_SUBJECT_OVERLAP = 0.6

_WORD = re.compile(r"[a-z]{4,}")
# Words that say nothing about the subject: modal verbs, quantity units and number words.
_STOP = frozenset(
    {
        "shall",
        "must",
        "should",
        "with",
        "within",
        "than",
        "that",
        "this",
        "least",
        "more",
        "less",
        "under",
        "after",
        "before",
        "from",
        "each",
        "every",
        "year",
        "years",
        "month",
        "months",
        "week",
        "weeks",
        "days",
        "hours",
        "minutes",
        "percent",
        "cent",
        "cedi",
        "cedis",
        "three",
        "four",
        "five",
        "seven",
        "eight",
        "nine",
        "eleven",
        "twelve",
        "fifteen",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "ninety",
        "hundred",
    }
)


def _instruments(claim: Claim, evidence: Mapping[str, EvidenceItem]) -> frozenset[str]:
    return frozenset(
        evidence[c.evidence_id].provenance.instrument_id
        for c in claim.citations
        if c.evidence_id in evidence
    )


def _subject(statement: str) -> frozenset[str]:
    return frozenset(w for w in _WORD.findall(statement.lower()) if w not in _STOP)


def _same_subject(a: str, b: str) -> bool:
    words_a, words_b = _subject(a), _subject(b)
    smaller = min(len(words_a), len(words_b))
    return smaller > 0 and len(words_a & words_b) / smaller >= MIN_SUBJECT_OVERLAP


def _values_differ(a: set[Quantity], b: set[Quantity]) -> bool:
    for kind in {q.kind for q in a} & {q.kind for q in b}:
        if {q.value for q in a if q.kind == kind} != {q.value for q in b if q.kind == kind}:
            return True
    return False


def _rule_conflicts(
    claims: Sequence[Claim], evidence: Mapping[str, EvidenceItem]
) -> list[ConflictNote]:
    out: list[ConflictNote] = []
    for a, b in combinations(claims, 2):
        inst_a, inst_b = _instruments(a, evidence), _instruments(b, evidence)
        if not inst_a or not inst_b or inst_a & inst_b:
            continue
        if not _values_differ(parsed_quantities(a.statement), parsed_quantities(b.statement)):
            continue
        if not _same_subject(a.statement, b.statement):
            continue
        out.append(
            ConflictNote(
                claim_ids=[a.claim_id, b.claim_id],
                instrument_ids=sorted(inst_a | inst_b),
                reason=RULE_REASON,
                source="rule",
            )
        )
    return out


def _checked_declared(
    declared: Sequence[ConflictNote],
    claims: Sequence[Claim],
    evidence: Mapping[str, EvidenceItem],
) -> list[ConflictNote]:
    by_id = {c.claim_id: c for c in claims}
    out: list[ConflictNote] = []
    for note in declared:
        named = [by_id.get(claim_id) for claim_id in note.claim_ids]
        if any(c is None for c in named) or len(set(note.claim_ids)) < 2:
            continue
        instruments = frozenset().union(*(_instruments(c, evidence) for c in named if c))
        if len(instruments) < 2:
            continue
        out.append(
            note.model_copy(update={"instrument_ids": sorted(instruments), "source": "model"})
        )
    return out


def detect_conflicts(
    claims: Sequence[Claim],
    evidence: Mapping[str, EvidenceItem],
    declared: Sequence[ConflictNote] = (),
) -> list[ConflictNote]:
    """Conflicts among *verified* claims: checked model declarations first, then the rule.
    A pair already declared by the model isn't reported again by the rule."""
    found = _checked_declared(declared, claims, evidence)
    seen = {frozenset(n.claim_ids) for n in found}
    for note in _rule_conflicts(claims, evidence):
        if not any(frozenset(note.claim_ids) <= s for s in seen):
            found.append(note)
    return found
