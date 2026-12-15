"""Which stored rows count as unreadable, and which provisions sit on low-quality OCR pages
(M2 review RAG S1, fixed in M3)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from financial_docs_copilot.domain.corpus import (
    IngestionState,
    Provision,
    ProvisionKind,
    VersionMetadata,
    VersionRecord,
    VersionStatus,
    ingestion_issue,
    provision_on_low_quality_page,
)
from financial_docs_copilot.domain.versioning import ReviewReason, resolve_records

AT = datetime(2026, 1, 1, tzinfo=UTC)
SHA = "a" * 64


def record(
    state: IngestionState = IngestionState.PARSED,
    provisions: int = 3,
    sha256: str | None = SHA,
) -> VersionRecord:
    return VersionRecord(
        id="row-1",
        instrument_id="act",
        manifest_key="act@2024",
        sha256=sha256,
        created_at=AT,
        metadata=VersionMetadata(
            version_label="2024",
            status=VersionStatus.IN_FORCE,
            verified=True,
            effective_from=date(2024, 1, 1),
        ),
        metadata_recorded_at=AT,
        metadata_seq=1,
        ingestion_state=state,
        provision_count=provisions,
    )


def test_a_parsed_row_with_provisions_is_readable() -> None:
    assert ingestion_issue(record()) is None


@pytest.mark.parametrize(
    ("row", "fragment"),
    [
        (record(state=IngestionState.NEEDS_MANUAL_REVIEW), "needs_manual_review"),
        (record(state=IngestionState.FETCHED), "fetched"),
        (record(provisions=0), "no provisions"),
        (record(sha256=None, state=IngestionState.REGISTERED), "no file"),
    ],
)
def test_unreadable_rows_name_the_reason(row: VersionRecord, fragment: str) -> None:
    issue = ingestion_issue(row)
    assert issue is not None and fragment in issue


def test_resolve_records_never_reports_an_unreadable_row_in_force() -> None:
    r = resolve_records([record(provisions=0)], date(2025, 1, 1))
    assert r.in_force == ()
    (item,) = r.needs_review
    assert item.reason is ReviewReason.UNREADABLE


def _provision(page_start: int, page_end: int) -> Provision:
    return Provision(
        id="p",
        version_id="row-1",
        parent_id=None,
        kind=ProvisionKind.SECTION,
        path="s.1",
        label="1.",
        text="1. Text.",
        char_start=0,
        char_end=8,
        subtree_char_end=8,
        page_start=page_start,
        page_end=page_end,
        depth=0,
        content_hash="b" * 64,
    )


@pytest.mark.parametrize(
    ("start", "end", "low", "expected"),
    [
        (1, 1, (), False),
        (1, 1, (2,), False),
        (2, 2, (2,), True),
        (1, 3, (2,), True),  # spans a low-quality page
        (3, 4, (1, 2), False),
    ],
)
def test_provision_on_low_quality_page(
    start: int, end: int, low: tuple[int, ...], expected: bool
) -> None:
    assert provision_on_low_quality_page(_provision(start, end), low) is expected
