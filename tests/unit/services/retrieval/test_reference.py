"""Direct provision-reference parsing (M3-AT4 support): targets and instrument identification,
which is never guessed (INV-04)."""

from __future__ import annotations

import pytest

from financial_docs_copilot.domain.corpus import Instrument, InstrumentType
from financial_docs_copilot.services.ingestion.crossrefs import reference_targets
from financial_docs_copilot.services.retrieval.reference import (
    instrument_aliases,
    normalise_abbreviations,
    parse_reference,
)


def inst(iid: str, kind: InstrumentType, title: str, ref: str | None = None) -> Instrument:
    return Instrument(
        id=iid, issuer="X", instrument_type=kind, title=title, reference_no=ref, jurisdiction="EX"
    )


ACT = inst("act", InstrumentType.ACT, "Examplia Banking Act, 2024 (Act 9001)", "Act 9001")
KYC = inst("kyc", InstrumentType.DIRECTIVE, "Know Your Customer Directive", "CBE/KYC")
AML = inst("aml", InstrumentType.DIRECTIVE, "Synthetic AML Directive", "SFIU/AML")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("section 12(3)(b)", ["s.12 > (3)(b)"]),
        ("paragraph 4.2", ["s.4 > 4.2"]),
        ("paragraph 4.3(a)", ["s.4 > 4.3 > (a)"]),
        ("subsection (2) of section 4", ["s.4 > (2)"]),
        ("sections 6 and 7", ["s.6", "s.7"]),
        ("regulation 5", ["s.5"]),
        ("what does the Act say about licences?", []),
        ("subsection (2)", []),  # relative: needs a citing provision
    ],
)
def test_reference_targets(text: str, expected: list[str]) -> None:
    assert reference_targets(text) == expected


@pytest.mark.parametrize(
    ("query", "normalised"),
    [
        ("s. 12(3)(b)", "section 12(3)(b)"),
        ("s12", "section 12"),
        ("sec. 4", "section 4"),
        ("para 4.1", "paragraph 4.1"),
        ("reg. 5", "regulation 5"),
        ("this is 5 items", "this is 5 items"),  # 'is 5' is not 's 5'
    ],
)
def test_abbreviations(query: str, normalised: str) -> None:
    assert normalise_abbreviations(query) == normalised


def test_alias_names_the_instrument() -> None:
    parsed = parse_reference("paragraph 4.1 of the Know Your Customer Directive", [ACT, KYC, AML])
    assert parsed is not None
    assert parsed.targets == ("s.4 > 4.1",) and parsed.instrument_ids == ("kyc",)


def test_reference_number_names_the_instrument() -> None:
    parsed = parse_reference("s. 3(2)(c) of Act 9001", [ACT, KYC])
    assert parsed is not None and parsed.instrument_ids == ("act",)


def test_generic_name_resolves_only_when_one_instrument_has_that_type() -> None:
    parsed = parse_reference("section 3(2)(c) of the Act", [ACT, KYC, AML])
    assert parsed is not None and parsed.instrument_ids == ("act",)
    ambiguous = parse_reference("paragraph 4.1 of the Directive", [ACT, KYC, AML])
    assert ambiguous is not None and ambiguous.instrument_ids == ()  # two directives: no guess


def test_no_reference_returns_none() -> None:
    assert parse_reference("how long are records kept?", [ACT]) is None


def test_an_alias_claimed_by_two_instruments_is_dropped() -> None:
    a = inst("a", InstrumentType.DIRECTIVE, "Same Title Directive")
    b = inst("b", InstrumentType.NOTICE, "Same Title Directive")
    assert "same title directive" not in instrument_aliases([a, b])
