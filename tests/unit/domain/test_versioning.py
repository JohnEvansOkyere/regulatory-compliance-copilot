"""M2-AT4 (and the date half of AT8): `resolve_in_force` table tests (INV-06)."""

from __future__ import annotations

from datetime import date

import pytest

from financial_docs_copilot.domain.corpus import (
    InstrumentVersion,
    ProvisionAmendment,
    RelationType,
    VersionRelation,
    VersionStatus,
)
from financial_docs_copilot.domain.versioning import (
    ExclusionReason,
    ReviewReason,
    resolve_in_force,
)

S = VersionStatus
D = date.fromisoformat


def v(
    vid: str, status: VersionStatus = S.IN_FORCE, start: str | None = "2024-01-01", **kw: object
) -> InstrumentVersion:
    instrument, label = vid.split("@")
    return InstrumentVersion.model_validate(
        {
            "id": vid,
            "instrument_id": instrument,
            "version_label": label,
            "status": status,
            "verified": kw.pop("verified", True),
            "effective_from": start,
            **kw,
        }
    )


KYC_V1 = v("kyc@1", S.SUPERSEDED, "2024-07-01")
KYC_V2 = v("kyc@2", S.IN_FORCE, "2025-07-01")
NOTICE = v("notice@1", S.IN_FORCE, "2026-01-01")
DRAFT = v("guide@draft", S.DRAFT, None)
OLD = v("circ@2019", S.REVOKED, "2019-01-01", effective_to="2024-06-03")
UNDATED = v("undated@1", S.IN_FORCE, None, effective_from_text="from the date of issue")
UNVERIFIED = v("unver@1", S.IN_FORCE, "2020-01-01", verified=False)
CATALOGUE = [KYC_V1, KYC_V2, NOTICE, DRAFT, OLD, UNDATED, UNVERIFIED]
RELATIONS = [
    VersionRelation(
        from_version_id="kyc@2", to_version_id="kyc@1", relation=RelationType.SUPERSEDES,
        effective_on=D("2025-07-01"), evidence="para 1.3",
    ),
    VersionRelation(
        from_version_id="notice@1", to_version_id="kyc@2", relation=RelationType.AMENDS,
        effective_on=D("2026-01-01"),
        provision_scope=(ProvisionAmendment(target_path="s.6 > 6.2", source_path="s.1 > 1.2"),),
    ),
]  # fmt: skip
ALL = ["kyc", "notice", "guide", "circ", "undated", "unver"]


def _resolve(
    as_of: str,
    catalogue: list[InstrumentVersion] | None = None,
    relations: list[VersionRelation] | None = None,
    ids: list[str] | None = None,
):  # type: ignore[no-untyped-def]
    return resolve_in_force(
        catalogue or CATALOGUE, RELATIONS if relations is None else relations, ids or ALL, D(as_of)
    )


@pytest.mark.parametrize(
    ("as_of", "kyc_version"),
    [
        ("2024-06-30", None),  # before v1 starts
        ("2024-07-01", "kyc@1"),  # v1's first day
        ("2025-06-30", "kyc@1"),  # day before v2
        ("2025-07-01", "kyc@2"),  # v2 takes over on its effective date
        ("2030-01-01", "kyc@2"),
    ],
)
def test_before_v2_is_v1_after_is_v2(as_of: str, kyc_version: str | None) -> None:
    r = _resolve(as_of)
    found = [x.version_id for x in r.in_force if x.instrument_id == "kyc"]
    assert found == ([kyc_version] if kyc_version else [])


@pytest.mark.parametrize(
    ("as_of", "amended"),
    [("2025-12-31", False), ("2026-01-01", True), ("2027-06-01", True)],
)
def test_partial_amendment_applies_from_its_effective_date(as_of: str, amended: bool) -> None:
    r = _resolve(as_of)
    (kyc,) = [x for x in r.in_force if x.instrument_id == "kyc"]
    if amended:
        (a,) = kyc.amendments
        assert (a.target_path, a.source_version_id, a.source_path) == (
            "s.6 > 6.2", "notice@1", "s.1 > 1.2",
        )  # fmt: skip
    else:
        assert kyc.amendments == ()


@pytest.mark.parametrize("as_of", ["2020-01-01", "2026-06-01", "2099-01-01"])
def test_drafts_are_never_in_force(as_of: str) -> None:
    r = _resolve(as_of)
    assert "guide@draft" not in r.version_ids()
    assert any(
        e.version_id == "guide@draft" and e.reason is ExclusionReason.DRAFT for e in r.excluded
    )


def test_a_draft_never_supersedes_or_amends() -> None:
    draft_v3 = v("kyc@3", S.DRAFT, "2025-08-01")
    rels = [
        *RELATIONS,
        VersionRelation(
            from_version_id="kyc@3", to_version_id="kyc@2", relation=RelationType.SUPERSEDES
        ),
        VersionRelation(
            from_version_id="kyc@3", to_version_id="kyc@2", relation=RelationType.AMENDS,
            provision_scope=(ProvisionAmendment(target_path="s.4 > 4.1", source_path="s.4 > 4.1"),),
        ),
    ]  # fmt: skip
    r = _resolve("2025-09-01", [*CATALOGUE, draft_v3], rels)
    (kyc,) = [x for x in r.in_force if x.instrument_id == "kyc"]
    assert kyc.version_id == "kyc@2" and kyc.amendments == () and kyc.uncertain_amendments == ()


@pytest.mark.parametrize(
    ("as_of", "in_force"), [("2020-05-05", True), ("2024-06-03", False), ("2026-01-01", False)]
)
def test_revoked_instruments_are_excluded_after_revocation(as_of: str, in_force: bool) -> None:
    r = _resolve(as_of)
    assert ("circ@2019" in r.version_ids()) is in_force
    if not in_force:
        assert any(
            e.version_id == "circ@2019" and e.reason is ExclusionReason.ENDED for e in r.excluded
        )


def test_revoked_status_without_an_end_date_goes_to_review() -> None:
    revoked = v("gone@1", S.REVOKED, "2019-01-01")
    r = _resolve("2026-01-01", [revoked], [], ["gone"])
    assert r.in_force == ()
    (item,) = r.needs_review
    assert item.reason is ReviewReason.END_DATE_UNKNOWN


def test_null_effective_date_is_needs_review_never_in_force() -> None:
    """M2-AT8 (date half): no day stated → human review, with the source's wording."""
    for as_of in ("2000-01-01", "2026-01-01", "2099-01-01"):
        r = _resolve(as_of)
        assert "undated@1" not in r.version_ids()
        (item,) = [x for x in r.needs_review if x.version_id == "undated@1"]
        assert item.reason is ReviewReason.EFFECTIVE_DATE_UNKNOWN
        assert item.detail == "from the date of issue"


def test_unverified_entries_go_to_review() -> None:
    r = _resolve("2026-01-01")
    assert "unver@1" not in r.version_ids()
    assert [x.reason for x in r.needs_review if x.version_id == "unver@1"] == [
        ReviewReason.UNVERIFIED
    ]


def test_supersession_by_an_unverified_or_undated_version_goes_to_review() -> None:
    new_unverified = v("kyc@3", S.IN_FORCE, "2026-01-01", verified=False)
    rels = [
        *RELATIONS,
        VersionRelation(
            from_version_id="kyc@3", to_version_id="kyc@2", relation=RelationType.SUPERSEDES
        ),
    ]
    r = _resolve("2026-02-01", [*CATALOGUE, new_unverified], rels)
    assert not [x for x in r.in_force if x.instrument_id == "kyc"]
    reasons = {(x.version_id, x.reason) for x in r.needs_review if x.instrument_id == "kyc"}
    assert reasons == {("kyc@2", ReviewReason.END_DATE_UNKNOWN), ("kyc@3", ReviewReason.UNVERIFIED)}
    # before the unverified version's stated date, v2 still applies
    r_before = _resolve("2025-12-01", [*CATALOGUE, new_unverified], rels)
    assert "kyc@2" in r_before.version_ids()


def test_two_current_versions_without_a_relation_conflict() -> None:
    a = v("x@1", S.IN_FORCE, "2024-01-01")
    b = v("x@2", S.IN_FORCE, "2025-01-01")
    r = _resolve("2025-06-01", [a, b], [], ["x"])
    assert r.in_force == ()
    assert {(i.version_id, i.reason) for i in r.needs_review} == {
        ("x@1", ReviewReason.CONFLICTING_VERSIONS),
        ("x@2", ReviewReason.CONFLICTING_VERSIONS),
    }


def test_amendment_with_unknown_date_marks_provisions_uncertain() -> None:
    notice = v("notice@2", S.IN_FORCE, None, effective_from_text="date of issue")
    rels = [
        VersionRelation(
            from_version_id="notice@2", to_version_id="kyc@2", relation=RelationType.AMENDS,
            provision_scope=(ProvisionAmendment(target_path="s.4 > 4.1", source_path="s.1 > 1.1"),),
        )
    ]  # fmt: skip
    r = _resolve("2026-01-01", [KYC_V2, notice], rels, ["kyc"])
    (kyc,) = r.in_force
    assert kyc.amendments == ()
    (unsure,) = kyc.uncertain_amendments
    assert unsure.target_paths == ("s.4 > 4.1",) and "date" in unsure.reason


def test_only_requested_instruments_are_returned() -> None:
    r = _resolve("2026-01-01", ids=["notice"])
    assert [x.instrument_id for x in r.in_force] == ["notice"]
    assert r.needs_review == () and r.excluded == ()


def test_result_is_deterministic_regardless_of_input_order() -> None:
    assert _resolve("2026-01-01", list(reversed(CATALOGUE)), list(reversed(RELATIONS))) == _resolve(
        "2026-01-01"
    )


# ── unreadable versions (M2 review RAG S1, fixed in M3) ──


def _resolve_unreadable(as_of: str, unreadable: dict[str, str]):  # type: ignore[no-untyped-def]
    return resolve_in_force(CATALOGUE, RELATIONS, ALL, D(as_of), unreadable)


def test_an_unreadable_version_goes_to_review_not_in_force() -> None:
    r = _resolve_unreadable("2025-08-01", {"kyc@2": "no provisions were found"})
    assert "kyc@2" not in r.version_ids()
    (item,) = [i for i in r.needs_review if i.version_id == "kyc@2"]
    assert item.reason is ReviewReason.UNREADABLE and "no provisions" in item.detail


def test_an_unreadable_successor_still_ends_the_version_it_supersedes() -> None:
    # The old text stopped applying whether or not we can read the new one.
    r = _resolve_unreadable("2025-08-01", {"kyc@2": "ingestion state is failed_terminal"})
    assert "kyc@1" not in r.version_ids()
    assert any(e.version_id == "kyc@1" for e in r.excluded)


def test_an_amendment_from_an_unreadable_version_is_uncertain() -> None:
    r = _resolve_unreadable("2026-06-01", {"notice@1": "no provisions were found"})
    (kyc,) = [x for x in r.in_force if x.instrument_id == "kyc"]
    assert kyc.amendments == ()
    (unsure,) = kyc.uncertain_amendments
    assert unsure.target_paths == ("s.6 > 6.2",) and "unreadable" in unsure.reason
