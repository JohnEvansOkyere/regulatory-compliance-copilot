"""Read a provision as it stood on the as-of date, with partial amendments applied (M2-AT4).

`resolve_in_force` (domain) decides *which* versions and amendments apply; this only looks up
the text. An amended provision is shown with the amending instrument's text and provenance, so
a citation points at the words that actually applied (INV-05, INV-08).

An amendment also affects the provisions around its target, decided by character spans in the
target's version (so a Part, whose path doesn't prefix its sections' paths, is covered too):

* the target itself → the amending text replaces it;
* a provision *inside* a replaced or uncertain target → its old text no longer applies (or may
  not), so it is not citable;
* a provision that *contains* an amended or uncertain target → only its own words are served,
  never the full text with the old wording of the amended part inside it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from financial_docs_copilot.domain.corpus import Provision
from financial_docs_copilot.domain.versioning import (
    AppliedAmendment,
    InForceResolution,
    InForceVersion,
)
from financial_docs_copilot.services.ingestion.crossrefs import strip_part


class Effect(StrEnum):
    UNCHANGED = "unchanged"
    REPLACED = "replaced"  # the amending provision's text applies
    OWN_TEXT_ONLY = "own_text_only"  # contains an amended part: serve only its own words
    NOT_CITABLE = "not_citable"  # superseded, or whether it applies is uncertain


@dataclass(frozen=True)
class AmendmentEffect:
    effect: Effect
    amendment: AppliedAmendment | None = None
    reason: str | None = None


def _inside(inner: Provision, outer: Provision) -> bool:
    """`inner` lies strictly within `outer`'s subtree."""
    return (
        inner.id != outer.id
        and outer.char_start <= inner.char_start
        and inner.subtree_char_end <= outer.subtree_char_end
    )


def amendment_effect(
    entry: InForceVersion, p: Provision, version_provisions: Sequence[Provision]
) -> AmendmentEffect:
    """How the in-force amendments of `entry` (p's version) affect provision `p`."""
    key = strip_part(p.path)

    def targets(path: str) -> list[Provision]:
        t = strip_part(path)
        return [q for q in version_provisions if strip_part(q.path) == t]

    contains_amended = False
    for unsure in entry.uncertain_amendments:
        if not unsure.target_paths:
            return AmendmentEffect(Effect.NOT_CITABLE, reason=unsure.reason)
        for path in unsure.target_paths:
            if strip_part(path) == key or any(_inside(p, t) for t in targets(path)):
                return AmendmentEffect(Effect.NOT_CITABLE, reason=unsure.reason)
            if any(_inside(t, p) for t in targets(path)):
                contains_amended = True
    applied: list[AppliedAmendment] = []
    for a in entry.amendments:
        if strip_part(a.target_path) == key:
            applied.append(a)
        elif any(_inside(p, t) for t in targets(a.target_path)):
            return AmendmentEffect(
                Effect.NOT_CITABLE, reason=f"enclosing provision {a.target_path} was replaced"
            )
        elif any(_inside(t, p) for t in targets(a.target_path)):
            contains_amended = True
    if applied:
        return AmendmentEffect(Effect.REPLACED, max(applied, key=lambda a: a.effective_on))
    if contains_amended:
        return AmendmentEffect(Effect.OWN_TEXT_ONLY)
    return AmendmentEffect(Effect.UNCHANGED)


@dataclass(frozen=True)
class EffectiveProvision:
    provision: Provision  # the provision whose text applies (may belong to the amending version)
    amended_by_version_id: str | None
    needs_review: bool
    review_reason: str | None = None
    own_text_only: bool = False  # part of its subtree was amended: cite only its own text


def provision_as_of(
    resolution: InForceResolution,
    version_id: str,
    path: str,
    provisions_by_version: Mapping[str, Sequence[Provision]],
) -> EffectiveProvision | None:
    """The provision at `path` of `version_id` as it applied on the resolution's as-of date.

    Returns None if the version isn't in force on that date, or has no such provision.
    """
    entry = next((v for v in resolution.in_force if v.version_id == version_id), None)
    if entry is None:
        return None
    key = strip_part(path)
    provisions = provisions_by_version.get(version_id, ())
    own = next((p for p in provisions if strip_part(p.path) == key), None)
    if own is None:
        return None
    result = amendment_effect(entry, own, provisions)
    if result.effect is Effect.NOT_CITABLE:
        return EffectiveProvision(own, None, needs_review=True, review_reason=result.reason)
    if result.effect is Effect.OWN_TEXT_ONLY:
        return EffectiveProvision(own, None, needs_review=False, own_text_only=True)
    if result.effect is Effect.UNCHANGED:
        return EffectiveProvision(own, None, needs_review=False)
    latest = result.amendment
    if latest is None:  # REPLACED always carries its amendment
        return EffectiveProvision(own, None, needs_review=True, review_reason="amendment unknown")
    source = next(
        (
            p
            for p in provisions_by_version.get(latest.source_version_id, ())
            if strip_part(p.path) == strip_part(latest.source_path)
        ),
        None,
    )
    if source is None:
        return EffectiveProvision(
            own,
            None,
            needs_review=True,
            review_reason=(
                f"amending text {latest.source_path} not found in {latest.source_version_id}"
            ),
        )
    return EffectiveProvision(source, latest.source_version_id, needs_review=False)
