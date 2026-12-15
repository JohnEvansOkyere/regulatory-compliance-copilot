"""M2-AT1: the synthetic instruments parse to the gold provision tree, and every character of
body text belongs to exactly one provision or is flagged."""

from __future__ import annotations

import pytest

from ._synthetic import VERSION_IDS, SyntheticCorpus


@pytest.mark.parametrize("version_id", VERSION_IDS)
def test_tree_matches_gold(corpus: SyntheticCorpus, version_id: str) -> None:
    sv = corpus.structured[version_id]
    got = [{"path": p.path, "label": p.label, "heading": p.heading} for p in sv.provisions]
    assert got == corpus.gold[version_id]["tree"]


@pytest.mark.parametrize("version_id", VERSION_IDS)
def test_every_body_character_is_owned_exactly_once(
    corpus: SyntheticCorpus, version_id: str
) -> None:
    sv = corpus.structured[version_id]
    text = sv.canonical.text
    owners = [0] * len(text)
    for span in [*sv.provisions, *sv.flagged]:
        for i in range(span.char_start, span.char_end):
            owners[i] += 1
    for i, ch in enumerate(text):
        if not ch.isspace():
            assert owners[i] == 1, f"char {i} {text[max(0, i - 20) : i + 20]!r} owned {owners[i]}x"


@pytest.mark.parametrize("version_id", VERSION_IDS)
def test_parents_contain_children(corpus: SyntheticCorpus, version_id: str) -> None:
    sv = corpus.structured[version_id]
    by_id = {p.id: p for p in sv.provisions}
    for p in sv.provisions:
        if p.parent_id is None:
            assert p.depth == 0
            continue
        parent = by_id[p.parent_id]
        assert parent.char_start < p.char_start < parent.subtree_char_end
        assert p.subtree_char_end <= parent.subtree_char_end
        assert p.depth == parent.depth + 1
        assert p.path.startswith(parent.path)


def test_front_matter_is_flagged_not_dropped(corpus: SyntheticCorpus) -> None:
    sv = corpus.structured["syn-act@2024"]
    (front,) = sv.flagged
    assert front.reason == "front_matter"
    assert sv.canonical.text[front.char_start : front.char_end].startswith("EXAMPLIA BANKING ACT")
    assert "ENACTED by the Parliament" in sv.canonical.text[front.char_start : front.char_end]


def test_synthetic_corpus_has_no_anomalies(corpus: SyntheticCorpus) -> None:
    assert {vid: sv.anomalies for vid, sv in corpus.structured.items() if sv.anomalies} == {}


def test_reingesting_gives_identical_ids(corpus: SyntheticCorpus) -> None:
    from ._synthetic import build_corpus

    again = build_corpus()
    for vid, sv in corpus.structured.items():
        assert [p.id for p in again.structured[vid].provisions] == [p.id for p in sv.provisions]
        assert [p.content_hash for p in again.structured[vid].provisions] == [
            p.content_hash for p in sv.provisions
        ]
