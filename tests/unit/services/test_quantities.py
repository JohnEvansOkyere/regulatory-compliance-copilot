"""Quantity parsing shared by the citation verifier and conflict detection (INV-06)."""

from __future__ import annotations

from financial_docs_copilot.services.quantities import Quantity, parsed_quantities, quantities


def test_written_and_numeric_forms_compare_equal() -> None:
    assert parsed_quantities("six years") == parsed_quantities("6 years")
    assert parsed_quantities("forty-eight hours") == {Quantity("hour", 48.0)}
    assert parsed_quantities("10 per cent") == parsed_quantities("10%")
    assert parsed_quantities("GHS 10,000,000") == parsed_quantities("10000000 cedis")


def test_unrecognised_text_yields_nothing() -> None:
    assert parsed_quantities("as soon as practicable") == set()
    assert quantities("records") == set()


def test_as_written_form_is_kept_for_quote_matching() -> None:
    assert quantities("at least Six-Years after") == {"six years"}


def test_large_and_compound_amounts() -> None:
    assert parsed_quantities("fifty thousand cedis") == {Quantity("cedi", 50_000)}
    assert parsed_quantities("GHS 10 million") == parsed_quantities("ten million cedis")
    assert parsed_quantities("one hundred and twenty days") == {Quantity("day", 120)}
    assert parsed_quantities("one thousand penalty units") == {Quantity("penalty unit", 1000)}


def test_working_days_are_not_days() -> None:
    assert parsed_quantities("three working days") == {Quantity("working day", 3)}
    assert parsed_quantities("three working days") != parsed_quantities("three days")
