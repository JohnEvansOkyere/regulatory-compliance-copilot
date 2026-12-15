"""`amendment_effect`: how an amendment affects its target, the provisions inside it, and the
provisions that contain it (review finding RAG B1 / S2, security S1; INV-08)."""

from __future__ import annotations

from datetime import date

from financial_docs_copilot.domain.corpus import Provision, ProvisionKind
from financial_docs_copilot.domain.versioning import (
    AppliedAmendment,
    InForceVersion,
    UncertainAmendment,
)
from financial_docs_copilot.services.ingestion.in_force_view import Effect, amendment_effect

_HASH = "0" * 64


def _p(pid: str, path: str, start: int, end: int, subtree_end: int, depth: int) -> Provision:
    return Provision(
        id=pid, version_id="v", parent_id=None, kind=ProvisionKind.SECTION, path=path,
        label=pid, text="x" * (end - start), page_start=1, page_end=1, char_start=start,
        char_end=end, subtree_char_end=subtree_end, depth=depth, content_hash=_HASH,
    )  # fmt: skip


PART = _p("part", "Part II", 0, 10, 100, 0)
S12 = _p("s12", "Part II > s.12", 10, 20, 100, 1)
S12_3 = _p("s12-3", "Part II > s.12 > (3)", 50, 60, 100, 2)
S12_3_B = _p("s12-3-b", "Part II > s.12 > (3)(b)", 80, 100, 100, 3)
S12_1 = _p("s12-1", "Part II > s.12 > (1)", 20, 50, 50, 2)
ALL = [PART, S12, S12_1, S12_3, S12_3_B]


def _amend(target: str) -> InForceVersion:
    return InForceVersion(
        instrument_id="i", version_id="v",
        amendments=(AppliedAmendment(
            target_path=target, source_version_id="n", source_path="para.1",
            effective_on=date(2026, 1, 1),
        ),),
    )  # fmt: skip


def test_target_is_replaced() -> None:
    assert amendment_effect(_amend("s.12 > (3)"), S12_3, ALL).effect is Effect.REPLACED


def test_inside_a_replaced_target_is_not_citable() -> None:
    assert amendment_effect(_amend("s.12 > (3)"), S12_3_B, ALL).effect is Effect.NOT_CITABLE
    assert amendment_effect(_amend("s.12"), S12_1, ALL).effect is Effect.NOT_CITABLE


def test_containing_an_amended_target_serves_own_text_only() -> None:
    assert amendment_effect(_amend("s.12 > (3)"), S12, ALL).effect is Effect.OWN_TEXT_ONLY
    # A Part's path doesn't prefix "s.12 > (3)": containment is decided by spans.
    assert amendment_effect(_amend("s.12 > (3)"), PART, ALL).effect is Effect.OWN_TEXT_ONLY


def test_siblings_are_unchanged() -> None:
    assert amendment_effect(_amend("s.12 > (3)"), S12_1, ALL).effect is Effect.UNCHANGED


def test_uncertain_amendment_blocks_target_and_descendants_and_trims_ancestors() -> None:
    entry = InForceVersion(
        instrument_id="i", version_id="v",
        uncertain_amendments=(UncertainAmendment(
            source_version_id="n", target_paths=("s.12 > (3)",), reason="unknown date"
        ),),
    )  # fmt: skip
    assert amendment_effect(entry, S12_3, ALL).effect is Effect.NOT_CITABLE
    assert amendment_effect(entry, S12_3_B, ALL).effect is Effect.NOT_CITABLE
    assert amendment_effect(entry, S12, ALL).effect is Effect.OWN_TEXT_ONLY
    assert amendment_effect(entry, S12_1, ALL).effect is Effect.UNCHANGED


def test_uncertain_amendment_without_scope_blocks_everything() -> None:
    entry = InForceVersion(
        instrument_id="i", version_id="v",
        uncertain_amendments=(UncertainAmendment(
            source_version_id="n", target_paths=(), reason="scope unknown"
        ),),
    )  # fmt: skip
    assert all(amendment_effect(entry, p, ALL).effect is Effect.NOT_CITABLE for p in ALL)
