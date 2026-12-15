"""M2-AT4 on the parsed synthetic corpus: the amended subsection shows the Notice's text after
its effective date, and the version switch happens on v2's date."""

from __future__ import annotations

from datetime import date

from financial_docs_copilot.domain.versioning import resolve_in_force
from financial_docs_copilot.services.ingestion.in_force_view import provision_as_of

from ._synthetic import SyntheticCorpus


def _view(corpus: SyntheticCorpus, as_of: str, version_id: str, path: str):  # type: ignore[no-untyped-def]
    resolution = resolve_in_force(
        corpus.versions, corpus.relations, ["syn-kyc", "syn-notice-01"], date.fromisoformat(as_of)
    )
    by_version = {vid: sv.provisions for vid, sv in corpus.structured.items()}
    return provision_as_of(resolution, version_id, path, by_version)


def test_amended_paragraph_shows_notice_text_after_effective_date(corpus: SyntheticCorpus) -> None:
    before = _view(corpus, "2025-12-31", "syn-kyc@2025", "s.6 > 6.2")
    assert before is not None and before.amended_by_version_id is None
    assert "five years" in before.provision.text

    after = _view(corpus, "2026-01-01", "syn-kyc@2025", "s.6 > 6.2")
    assert after is not None
    assert after.amended_by_version_id == "syn-notice-01@2025"
    assert after.provision.version_id == "syn-notice-01@2025"  # provenance points at the Notice
    assert "ten years" in after.provision.text and not after.needs_review


def test_unamended_paragraph_is_unchanged(corpus: SyntheticCorpus) -> None:
    view = _view(corpus, "2026-06-01", "syn-kyc@2025", "s.6 > 6.1")
    assert view is not None and view.amended_by_version_id is None
    assert "seven years" in view.provision.text


def test_v1_applies_before_v2_and_not_after(corpus: SyntheticCorpus) -> None:
    v1 = _view(corpus, "2025-06-30", "syn-kyc@2024", "s.4 > 4.1")
    assert v1 is not None and "within fourteen days" in v1.provision.text
    assert _view(corpus, "2025-07-01", "syn-kyc@2024", "s.4 > 4.1") is None
    v2 = _view(corpus, "2025-07-01", "syn-kyc@2025", "s.4 > 4.1")
    assert v2 is not None and "before establishing" in v2.provision.text
