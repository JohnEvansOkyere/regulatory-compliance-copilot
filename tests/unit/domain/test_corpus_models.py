"""Knowledge-plane domain models: validation and the ingestion state machine."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from financial_docs_copilot.domain.corpus import (
    INGESTION_TRANSITIONS,
    CrossReference,
    IngestionState,
    InstrumentVersion,
    InvalidTransitionError,
    transition,
)

ST = IngestionState


def test_happy_path_transitions() -> None:
    state = ST.REGISTERED
    for nxt in (
        ST.FETCHED,
        ST.PARSED,
        ST.INDEXED,
        ST.OBLIGATIONS_SUGGESTED,
        ST.OBLIGATIONS_VERIFIED,
    ):
        state = transition(state, nxt)
    assert state is ST.OBLIGATIONS_VERIFIED


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ST.REGISTERED, ST.PARSED),
        (ST.FAILED_TERMINAL, ST.REGISTERED),
        (ST.OBLIGATIONS_VERIFIED, ST.FETCHED),
        (ST.NEEDS_MANUAL_REVIEW, ST.PARSED),
    ],
)
def test_illegal_transitions_raise(current: IngestionState, target: IngestionState) -> None:
    with pytest.raises(InvalidTransitionError):
        transition(current, target)


def test_every_state_has_a_rule_and_terminal_states_are_final() -> None:
    assert set(INGESTION_TRANSITIONS) == set(IngestionState)
    assert INGESTION_TRANSITIONS[ST.FAILED_TERMINAL] == frozenset()
    assert transition(ST.FAILED_RETRYABLE, ST.REGISTERED) is ST.REGISTERED
    assert transition(ST.NEEDS_MANUAL_REVIEW, ST.REGISTERED) is ST.REGISTERED


def test_version_dates_must_be_ordered() -> None:
    with pytest.raises(ValidationError):
        InstrumentVersion(
            id="x@1", instrument_id="x", version_label="1", status="in_force",
            effective_from=date(2025, 1, 1), effective_to=date(2024, 1, 1),
        )  # fmt: skip


def test_sha256_must_be_hex() -> None:
    with pytest.raises(ValidationError):
        InstrumentVersion(
            id="x@1", instrument_id="x", version_label="1", status="in_force", sha256="abc"
        )


def test_versions_are_unverified_by_default() -> None:
    assert (
        InstrumentVersion(
            id="x@1", instrument_id="x", version_label="1", status="in_force"
        ).verified
        is False
    )


def test_cross_reference_offsets_and_resolution() -> None:
    with pytest.raises(ValidationError):
        CrossReference(
            id="r",
            version_id="v",
            from_provision_id="p",
            raw_text="s",
            char_start=5,
            char_end=1,
            target_instrument_id="x",
            target_ref="s.1",
        )
    ref = CrossReference(
        id="r",
        version_id="v",
        from_provision_id="p",
        raw_text="s",
        char_start=1,
        char_end=5,
        target_instrument_id=None,
        target_ref="s.1",
    )
    assert ref.resolved is False
