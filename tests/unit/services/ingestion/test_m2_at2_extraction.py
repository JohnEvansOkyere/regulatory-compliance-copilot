"""M2-AT2: definitions and cross-references match gold with F1 >= the recorded threshold, and
unresolved references are listed.

Threshold note (INV-17): the gold labels and the rules were written by the same author for a
small synthetic corpus, so the measured F1 here shows the rules do what they claim on known
forms. It is not a measure of accuracy on real regulations (that is reported per instrument,
without gold, in the M2 ingestion report).
"""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from ._synthetic import VERSION_IDS, SyntheticCorpus

# Recorded in docs/PROGRESS.md. Measured 1.00 for both on 2026-12-15 (synthetic corpus).
DEFINITION_F1_THRESHOLD = 0.95
CROSS_REFERENCE_F1_THRESHOLD = 0.95


def f1(got: Iterable[tuple[object, ...]], expected: Iterable[tuple[object, ...]]) -> float:
    g, e = set(got), set(expected)
    if not g and not e:
        return 1.0
    tp = len(g & e)
    precision = tp / len(g) if g else 0.0
    recall = tp / len(e) if e else 0.0
    return 0.0 if tp == 0 else 2 * precision * recall / (precision + recall)


def _definitions(
    corpus: SyntheticCorpus, vid: str
) -> tuple[set[tuple[object, ...]], set[tuple[object, ...]]]:
    got = {
        (d.term, corpus.path_of(d.provision_id), corpus.path_of(d.scope_provision_id))
        for d in corpus.structured[vid].definitions
    }
    expected = {(g["term"], g["path"], g["scope_path"]) for g in corpus.gold[vid]["definitions"]}
    return got, expected


def _references(
    corpus: SyntheticCorpus, vid: str
) -> tuple[set[tuple[object, ...]], set[tuple[object, ...]]]:
    got = {
        (
            corpus.path_of(r.from_provision_id),
            r.target_instrument_id,
            r.external_instrument_ref,
            r.target_ref,
            corpus.path_of(r.to_provision_id),
        )
        for r in corpus.references[vid]
    }
    expected = {
        (
            g["from_path"],
            g["target_instrument_id"],
            g["external_instrument_ref"],
            g["target_ref"],
            g["resolved_path"],
        )
        for g in corpus.gold[vid]["cross_references"]
    }
    return got, expected


def test_definition_f1_meets_threshold(corpus: SyntheticCorpus) -> None:
    got: set[tuple[object, ...]] = set()
    expected: set[tuple[object, ...]] = set()
    for vid in VERSION_IDS:
        g, e = _definitions(corpus, vid)
        got |= {(vid, *t) for t in g}
        expected |= {(vid, *t) for t in e}
    assert f1(got, expected) >= DEFINITION_F1_THRESHOLD, got ^ expected


def test_cross_reference_f1_meets_threshold(corpus: SyntheticCorpus) -> None:
    got: set[tuple[object, ...]] = set()
    expected: set[tuple[object, ...]] = set()
    for vid in VERSION_IDS:
        g, e = _references(corpus, vid)
        got |= {(vid, *t) for t in g}
        expected |= {(vid, *t) for t in e}
    assert f1(got, expected) >= CROSS_REFERENCE_F1_THRESHOLD, got ^ expected


@pytest.mark.parametrize("version_id", VERSION_IDS)
def test_extraction_matches_gold_per_document(corpus: SyntheticCorpus, version_id: str) -> None:
    got, expected = _definitions(corpus, version_id)
    assert got == expected
    got, expected = _references(corpus, version_id)
    assert got == expected


def test_unresolved_references_are_listed_not_dropped(corpus: SyntheticCorpus) -> None:
    unresolved = [r for r in corpus.references["syn-act@2024"] if not r.resolved]
    assert sorted((r.target_ref, r.external_instrument_ref) for r in unresolved) == [
        ("s.15", None),  # no section 15 in the Act
        ("s.4", "Act 992"),  # Companies Act is not in the corpus
    ]
    external = next(r for r in unresolved if r.external_instrument_ref)
    assert external.target_instrument_id is None
    assert "Companies Act" in external.raw_text


def test_definition_scope_follows_the_text(corpus: SyntheticCorpus) -> None:
    sv = corpus.structured["syn-act@2024"]
    condition = next(d for d in sv.definitions if d.term == "condition")
    assert corpus.path_of(condition.scope_provision_id) == "Part II > s.4"
    bank = next(d for d in sv.definitions if d.term == "bank")
    assert bank.scope_provision_id is None
    assert bank.text.startswith("“bank” means a company licensed under section 3")
    assert bank.text.endswith("banking business;")


def test_nested_references_can_be_followed_across_instruments(corpus: SyntheticCorpus) -> None:
    """Directive 7.1 → Act s.8 → Act s.6 → Act s.6(1)."""
    hop1 = next(
        r
        for r in corpus.references["syn-kyc@2025"]
        if corpus.path_of(r.from_provision_id) == "s.7 > 7.1"
    )
    assert hop1.target_instrument_id == "syn-act" and hop1.target_version_hint == "2024"
    hop2 = [
        r for r in corpus.references["syn-act@2024"] if r.from_provision_id == hop1.to_provision_id
    ]
    assert {corpus.path_of(r.to_provision_id) for r in hop2 if r.resolved} == {
        "Part III > s.6",
        "Part III > s.7",
    }
    s6 = corpus.structured["syn-act@2024"].by_path("Part III > s.6 > (2)")
    assert s6 is not None
    hop3 = [r for r in corpus.references["syn-act@2024"] if r.from_provision_id == s6.id]
    assert [corpus.path_of(r.to_provision_id) for r in hop3] == ["Part III > s.6 > (1)"]


def test_reference_to_another_version_uses_the_year_hint(corpus: SyntheticCorpus) -> None:
    (amend, own) = sorted(corpus.references["syn-notice-01@2025"], key=lambda r: r.char_start)
    assert amend.target_instrument_id == "syn-kyc" and amend.target_version_hint == "2025"
    kyc_v2 = corpus.structured["syn-kyc@2025"].by_path("s.6 > 6.2")
    assert kyc_v2 is not None and amend.to_provision_id == kyc_v2.id
    assert own.target_instrument_id == "syn-notice-01" and own.target_ref == "s.1 > 1.2"
