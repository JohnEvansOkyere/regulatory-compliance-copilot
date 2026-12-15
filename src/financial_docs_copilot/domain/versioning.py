"""Which instrument versions apply on a date: deterministic, table-tested, never an LLM (INV-06).

`resolve_in_force` is conservative by design. When the corpus can't say for certain whether a
version applies (unverified entry, no stated effective day, an end date that isn't known, two
versions that both look current), the version is put in `needs_review` with the reason and is
*not* reported as in force (ADR-007, M2-AT8). It never guesses a day.

Rules, in order, for each version of a requested instrument:

1. `draft` versions are never in force.
2. Unverified versions go to review.
3. A version with no stated `effective_from` goes to review.
4. Before `effective_from`, the version is not yet in force.
5. A version ends at `effective_to`, or when a non-draft version that supersedes or revokes it
   takes effect (the relation's `effective_on`, else the other version's `effective_from`). If
   such an end exists but its date is unknown or the ending version is unverified, it goes to
   review. A version whose status says it ended but with no known end date also goes to review.
6. If more than one version of an instrument is left, they all go to review (conflict).
7. Partial amendments (`amends` with a `provision_scope`) from verified, non-draft versions whose
   date has arrived are applied as provision overlays. Amendments with an unknown date, an
   unverified source or no scope mark the version's affected provisions as uncertain.

A version whose stored text can't be read (`unreadable`: ingestion failed, no provisions; see
`corpus.ingestion_issue`) goes to review instead of being in force, and its amendments are
uncertain. It still *ends* the versions it supersedes or revokes: the old text stopped applying
whether or not we can read the new one, so the old version never comes back (M2 review RAG S1).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from enum import StrEnum

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.corpus import (
    InstrumentVersion,
    RelationType,
    VersionRecord,
    VersionRelation,
    VersionStatus,
    build_catalogue,
    current_versions,
    ingestion_issue,
)


class ExclusionReason(StrEnum):
    DRAFT = "draft"
    NOT_YET_EFFECTIVE = "not_yet_effective"
    ENDED = "ended"


class ReviewReason(StrEnum):
    UNVERIFIED = "unverified"
    EFFECTIVE_DATE_UNKNOWN = "effective_date_unknown"
    END_DATE_UNKNOWN = "end_date_unknown"
    CONFLICTING_VERSIONS = "conflicting_versions"
    UNREADABLE = "unreadable"  # stored text unusable: ingestion failed or found no provisions


class AppliedAmendment(DomainModel):
    target_path: str
    source_version_id: str
    source_path: str
    effective_on: date


class UncertainAmendment(DomainModel):
    """An amendment that may or may not apply on the as-of date. Callers must flag the affected
    provisions (or the whole version when `target_paths` is empty) for human review."""

    source_version_id: str
    target_paths: tuple[str, ...]
    reason: str


class InForceVersion(DomainModel):
    instrument_id: str
    version_id: str
    amendments: tuple[AppliedAmendment, ...] = ()
    uncertain_amendments: tuple[UncertainAmendment, ...] = ()


class ReviewItem(DomainModel):
    instrument_id: str
    version_id: str
    reason: ReviewReason
    detail: str


class ExcludedVersion(DomainModel):
    instrument_id: str
    version_id: str
    reason: ExclusionReason
    detail: str


class InForceResolution(DomainModel):
    as_of: date
    in_force: tuple[InForceVersion, ...]
    needs_review: tuple[ReviewItem, ...]
    excluded: tuple[ExcludedVersion, ...]

    def version_ids(self) -> frozenset[str]:
        return frozenset(v.version_id for v in self.in_force)


_ENDING = frozenset({RelationType.SUPERSEDES, RelationType.REVOKES})


def _start_of(relation: VersionRelation, source: InstrumentVersion | None) -> date | None:
    if relation.effective_on is not None:
        return relation.effective_on
    return source.effective_from if source is not None else None


def _end_check(
    version: InstrumentVersion,
    relations: Sequence[VersionRelation],
    by_id: dict[str, InstrumentVersion],
    as_of: date,
) -> tuple[str | None, str | None]:
    """Return (ended_detail, review_detail). At most one is set."""
    known_ends: list[tuple[date, str]] = []
    if version.effective_to is not None:
        known_ends.append((version.effective_to, "effective_to"))
    uncertain: list[str] = []
    for rel in relations:
        if rel.to_version_id != version.id or rel.relation not in _ENDING:
            continue
        source = by_id.get(rel.from_version_id)
        if source is not None and source.status is VersionStatus.DRAFT:
            continue  # a draft never ends anything
        when = _start_of(rel, source)
        label = f"{rel.relation} by {rel.from_version_id}"
        if when is None:
            uncertain.append(f"{label}: date not stated")
        elif source is None or not source.verified:
            if when <= as_of:
                uncertain.append(f"{label} on {when.isoformat()}: source unverified")
        else:
            known_ends.append((when, label))
    ended = sorted(d for d in known_ends if d[0] <= as_of)
    if ended:
        when, label = ended[0]
        return f"ended {when.isoformat()} ({label})", None
    if uncertain:
        return None, "; ".join(uncertain)
    if version.status in (VersionStatus.SUPERSEDED, VersionStatus.REVOKED) and not known_ends:
        return None, f"status is {version.status} but no end date is recorded"
    return None, None


def _amendments_for(
    version: InstrumentVersion,
    relations: Sequence[VersionRelation],
    by_id: dict[str, InstrumentVersion],
    as_of: date,
    unreadable: Mapping[str, str],
) -> tuple[tuple[AppliedAmendment, ...], tuple[UncertainAmendment, ...]]:
    applied: list[AppliedAmendment] = []
    uncertain: list[UncertainAmendment] = []
    for rel in relations:
        if rel.to_version_id != version.id or rel.relation is not RelationType.AMENDS:
            continue
        source = by_id.get(rel.from_version_id)
        if source is not None and source.status is VersionStatus.DRAFT:
            continue
        when = _start_of(rel, source)
        targets = tuple(p.target_path for p in rel.provision_scope or ())
        if when is not None and when > as_of:
            continue  # not yet effective: the amended text doesn't apply
        if source is None or not source.verified:
            reason = "amending version is unverified"
        elif rel.from_version_id in unreadable:
            reason = f"amending version is unreadable: {unreadable[rel.from_version_id]}"
        elif when is None:
            reason = "amendment date not stated"
        elif not rel.provision_scope:
            reason = "amendment scope not recorded"
        else:
            applied.extend(
                AppliedAmendment(
                    target_path=p.target_path,
                    source_version_id=rel.from_version_id,
                    source_path=p.source_path,
                    effective_on=when,
                )
                for p in rel.provision_scope
            )
            continue
        uncertain.append(
            UncertainAmendment(
                source_version_id=rel.from_version_id, target_paths=targets, reason=reason
            )
        )
    applied.sort(key=lambda a: (a.target_path, a.effective_on, a.source_version_id))
    return tuple(applied), tuple(uncertain)


def resolve_in_force(
    versions: Sequence[InstrumentVersion],
    relations: Sequence[VersionRelation],
    instrument_ids: Iterable[str],
    as_of: date,
    unreadable: Mapping[str, str] | None = None,
) -> InForceResolution:
    """Decide which versions of `instrument_ids` apply on `as_of` (see the module docstring).

    `versions` and `relations` are the corpus catalogue. Relations may point at versions of
    other instruments (a Notice amending a Directive), so pass the whole catalogue.
    `unreadable` maps version IDs whose stored text can't be used to the reason.
    """
    unreadable = unreadable or {}
    wanted = set(instrument_ids)
    by_id = {v.id: v for v in versions}
    excluded: list[ExcludedVersion] = []
    review: list[ReviewItem] = []
    candidates: dict[str, list[InstrumentVersion]] = {}

    for v in sorted(versions, key=lambda x: (x.instrument_id, x.id)):
        if v.instrument_id not in wanted:
            continue
        if v.status is VersionStatus.DRAFT:
            excluded.append(
                ExcludedVersion(
                    instrument_id=v.instrument_id,
                    version_id=v.id,
                    reason=ExclusionReason.DRAFT,
                    detail="drafts are never in force",
                )
            )
            continue
        if not v.verified:
            review.append(
                ReviewItem(
                    instrument_id=v.instrument_id,
                    version_id=v.id,
                    reason=ReviewReason.UNVERIFIED,
                    detail="manifest entry not yet verified against the source",
                )
            )
            continue
        if v.effective_from is None:
            review.append(
                ReviewItem(
                    instrument_id=v.instrument_id,
                    version_id=v.id,
                    reason=ReviewReason.EFFECTIVE_DATE_UNKNOWN,
                    detail=v.effective_from_text or "effective date not stated",
                )
            )
            continue
        if as_of < v.effective_from:
            excluded.append(
                ExcludedVersion(
                    instrument_id=v.instrument_id,
                    version_id=v.id,
                    reason=ExclusionReason.NOT_YET_EFFECTIVE,
                    detail=f"effective from {v.effective_from.isoformat()}",
                )
            )
            continue
        ended, unsure = _end_check(v, relations, by_id, as_of)
        if ended is not None:
            excluded.append(
                ExcludedVersion(
                    instrument_id=v.instrument_id,
                    version_id=v.id,
                    reason=ExclusionReason.ENDED,
                    detail=ended,
                )
            )
            continue
        if unsure is not None:
            review.append(
                ReviewItem(
                    instrument_id=v.instrument_id,
                    version_id=v.id,
                    reason=ReviewReason.END_DATE_UNKNOWN,
                    detail=unsure,
                )
            )
            continue
        candidates.setdefault(v.instrument_id, []).append(v)

    in_force: list[InForceVersion] = []
    for instrument_id, found in sorted(candidates.items()):
        if len(found) > 1:
            ids = ", ".join(v.id for v in found)
            review.extend(
                ReviewItem(
                    instrument_id=instrument_id,
                    version_id=v.id,
                    reason=ReviewReason.CONFLICTING_VERSIONS,
                    detail=f"more than one version applies with no recorded relation: {ids}",
                )
                for v in found
            )
            continue
        v = found[0]
        if v.id in unreadable:
            review.append(
                ReviewItem(
                    instrument_id=instrument_id,
                    version_id=v.id,
                    reason=ReviewReason.UNREADABLE,
                    detail=unreadable[v.id],
                )
            )
            continue
        applied, uncertain = _amendments_for(v, relations, by_id, as_of, unreadable)
        in_force.append(
            InForceVersion(
                instrument_id=instrument_id,
                version_id=v.id,
                amendments=applied,
                uncertain_amendments=uncertain,
            )
        )

    return InForceResolution(
        as_of=as_of,
        in_force=tuple(in_force),
        needs_review=tuple(review),
        excluded=tuple(excluded),
    )


def resolve_records(
    records: Sequence[VersionRecord],
    as_of: date,
    instrument_ids: Iterable[str] | None = None,
) -> InForceResolution:
    """`resolve_in_force` over stored rows: the current row per manifest entry, with rows whose
    text can't be read marked `unreadable`. Every reader of the corpus uses this, so the API,
    the agent tools and retrieval agree on what is in force (INV-06)."""
    versions, relations = build_catalogue(records)
    unreadable = {
        r.id: issue for r in current_versions(records) if (issue := ingestion_issue(r)) is not None
    }
    wanted = {v.instrument_id for v in versions} if instrument_ids is None else instrument_ids
    return resolve_in_force(versions, relations, wanted, as_of, unreadable)
