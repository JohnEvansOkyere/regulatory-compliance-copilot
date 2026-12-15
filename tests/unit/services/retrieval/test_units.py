"""Retrieval units: verbatim offsets (INV-05), headers kept out of text (INV-03), budgets,
never crossing provisions, deterministic IDs."""

from __future__ import annotations

import itertools

import pytest

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.domain.corpus import VersionRecord, current_versions
from financial_docs_copilot.domain.retrieval import UnitStrategy
from financial_docs_copilot.services.retrieval.units import UnitBudget, build_units

pytestmark = pytest.mark.anyio


async def _kyc(store: InMemoryCorpusStore) -> tuple[VersionRecord, str]:
    (row,) = [
        r for r in current_versions(await store.list_versions()) if r.manifest_key == "syn-kyc@2025"
    ]
    canonical = await store.canonical_text(row.id)
    assert canonical is not None
    return row, canonical


async def _build(
    store: InMemoryCorpusStore, strategy: UnitStrategy, budget: UnitBudget | None = None
):  # type: ignore[no-untyped-def]
    row, canonical = await _kyc(store)
    instrument = await store.get_instrument(row.instrument_id)
    assert instrument is not None
    provisions = await store.provisions(row.id)
    return (
        build_units(strategy, instrument, row, provisions, canonical, budget),
        canonical,
        provisions,
    )


@pytest.mark.parametrize("strategy", list(UnitStrategy))
async def test_unit_text_is_the_exact_canonical_slice(
    store: InMemoryCorpusStore, strategy: UnitStrategy
) -> None:
    units, canonical, _ = await _build(store, strategy)
    assert units
    for u in units:
        assert canonical[u.char_start : u.char_end] == u.text


async def test_heading_only_provisions_get_no_unit(store: InMemoryCorpusStore) -> None:
    units, _, _ = await _build(store, UnitStrategy.PROVISION)
    paths = {u.path for u in units}
    assert "s.4" not in paths  # '4. CUSTOMER DUE DILIGENCE'
    assert "s.4 > 4.2" not in paths  # '4.2 Risk assessment'
    assert "s.4 > 4.1" in paths and "s.4 > 4.2 > 4.2.1" in paths


async def test_provision_units_never_cross_provisions(store: InMemoryCorpusStore) -> None:
    units, _, provisions = await _build(store, UnitStrategy.PROVISION)
    by_id = {p.id: p for p in provisions}
    for u in units:
        p = by_id[u.provision_id]
        assert p.char_start <= u.char_start and u.char_end <= p.char_end


async def test_header_is_indexed_but_never_part_of_the_text(store: InMemoryCorpusStore) -> None:
    units, _, _ = await _build(store, UnitStrategy.PROVISION_HEADER)
    unit = next(u for u in units if u.path == "s.4 > 4.2 > 4.2.1")
    assert unit.header is not None
    assert unit.header.startswith("Know Your Customer Directive (2025)")
    assert "4.2 Risk assessment" in unit.header and "4. CUSTOMER DUE DILIGENCE" in unit.header
    assert unit.header not in unit.text and unit.index_text.startswith(unit.header)


async def test_plain_provision_units_have_no_header(store: InMemoryCorpusStore) -> None:
    units, _, _ = await _build(store, UnitStrategy.PROVISION)
    assert all(u.header is None and u.index_text == u.text for u in units)


async def test_long_provision_is_split_into_contiguous_pieces(store: InMemoryCorpusStore) -> None:
    units, _, provisions = await _build(
        store, UnitStrategy.PROVISION, UnitBudget(provision_words=5)
    )
    by_id = {p.id: p for p in provisions}
    pieces = [u for u in units if u.path == "s.2 > 2.2"]
    assert len(pieces) > 1
    assert [u.part for u in pieces] == list(range(len(pieces)))
    p = by_id[pieces[0].provision_id]
    assert pieces[0].char_start == p.char_start and pieces[-1].char_end == p.char_end
    for a, b in itertools.pairwise(pieces):
        assert a.char_end == b.char_start  # no gap, no overlap
    assert all(len(u.text.split()) <= 5 for u in pieces)


async def test_fixed_windows_overlap_and_name_every_provision(store: InMemoryCorpusStore) -> None:
    budget = UnitBudget(window_words=20, window_overlap=5)
    units, _, provisions = await _build(store, UnitStrategy.FIXED, budget)
    assert len(units) > 2
    for a, b in itertools.pairwise(units):
        assert b.char_start < a.char_end  # windows overlap
    by_id = {p.id: p for p in provisions}
    for u in units:
        assert len(u.text.split()) <= 20
        for pid in u.provision_ids:
            p = by_id[pid]
            assert p.char_start < u.char_end and p.char_end > u.char_start


async def test_unit_ids_are_deterministic_and_unique(store: InMemoryCorpusStore) -> None:
    first, _, _ = await _build(store, UnitStrategy.PROVISION_HEADER)
    second, _, _ = await _build(store, UnitStrategy.PROVISION_HEADER)
    assert [u.id for u in first] == [u.id for u in second]
    assert len({u.id for u in first}) == len(first)
    plain, _, _ = await _build(store, UnitStrategy.PROVISION)
    assert not {u.id for u in plain} & {u.id for u in first}  # strategy is part of the ID
