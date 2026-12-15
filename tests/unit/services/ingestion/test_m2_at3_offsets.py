"""M2-AT3: page numbers and char offsets slice back to the exact provision text."""

from __future__ import annotations

import pytest

from ._synthetic import VERSION_IDS, SyntheticCorpus


@pytest.mark.parametrize("version_id", VERSION_IDS)
def test_offsets_slice_back_to_exact_text(corpus: SyntheticCorpus, version_id: str) -> None:
    sv = corpus.structured[version_id]
    text = sv.canonical.text
    for p in sv.provisions:
        assert text[p.char_start : p.char_end] == p.text
    for d in sv.definitions:
        assert text[d.char_start : d.char_end] == d.text
    for r in corpus.references[version_id]:
        assert text[r.char_start : r.char_end] == r.raw_text


@pytest.mark.parametrize("version_id", VERSION_IDS)
def test_pages_contain_the_provision(corpus: SyntheticCorpus, version_id: str) -> None:
    sv = corpus.structured[version_id]
    starts = sv.canonical.page_starts
    for p in sv.provisions:
        first_line = p.text.split("\n", 1)[0]
        page_from = starts[p.page_start - 1]
        page_to = starts[p.page_start] if p.page_start < len(starts) else len(sv.canonical.text)
        assert first_line in sv.canonical.text[page_from:page_to]
        assert p.page_start <= p.page_end


def test_page_break_inside_a_section(corpus: SyntheticCorpus) -> None:
    """Act s.5 starts on page 1 and continues on page 2; page furniture is gone."""
    sv = corpus.structured["syn-act@2024"]
    s5 = sv.by_path("Part II > s.5")
    s5_2 = sv.by_path("Part II > s.5 > (2)")
    assert s5 is not None and s5_2 is not None
    assert (s5.page_start, s5_2.page_start) == (1, 2)
    full = sv.canonical.text[s5.char_start : s5.subtree_char_end]
    assert "Page 1 of 2" not in full
    assert full.startswith("Revocation of licence\n5. (1)")
    assert full.endswith("an opportunity to be heard within fourteen days.")
    assert sv.canonical.furniture_removed == (1, 1)


def test_wrapped_lines_stay_in_their_provision(corpus: SyntheticCorpus) -> None:
    sv = corpus.structured["syn-act@2024"]
    s8 = sv.by_path("Part III > s.8")
    assert s8 is not None
    assert s8.text.endswith("(Act\n992).")  # the reference wraps across a line in the PDF
