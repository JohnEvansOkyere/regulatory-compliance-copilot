"""Glossary query expansion: word boundaries, reverse entries, no duplicates, strict loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from financial_docs_copilot.services.retrieval.expansion import load_glossary, parse_glossary

ROOT = Path(__file__).resolve().parents[4]
G = parse_glossary(
    {"version": "t1", "terms": {"KYC": ["know your customer"], "MoMo": ["mobile money"]}}
)


def test_acronym_adds_long_form_and_keeps_the_question() -> None:
    expanded, added = G.expand("Can MoMo agents do KYC?")
    assert expanded.startswith("Can MoMo agents do KYC?")
    assert added == ("know your customer", "mobile money")


def test_long_form_adds_acronym() -> None:
    assert G.expand("know your customer rules")[1] == ("KYC",)


def test_matches_whole_words_only() -> None:
    assert G.expand("the KYCX form and momoney")[1] == ()


def test_nothing_added_twice_or_when_present() -> None:
    assert G.expand("KYC (know your customer) and KYC")[1] == ()


@pytest.mark.parametrize(
    "data",
    [
        {"terms": {"KYC": ["x"]}},  # no version
        {"version": "v", "terms": ["KYC"]},
        {"version": "v", "terms": {"KYC": "know your customer"}},
        {"version": "v", "terms": {"KYC": [""]}},
    ],
)
def test_malformed_glossary_is_rejected(data: object) -> None:
    with pytest.raises(ValueError):
        parse_glossary(data)


def test_repository_glossary_loads_and_covers_ghanaian_terms() -> None:
    g = load_glossary(ROOT / "config" / "glossary.yaml")
    for term in ("MoMo", "EMI", "PSP", "susu", "Ghana Card", "KYC", "STR", "PEP"):
        assert term in g.entries, term
    assert "mobile money" in g.expand("MoMo float limits")[1]
