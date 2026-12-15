"""Read a provision as it stood on the as-of date, with partial amendments applied (M2-AT4).

`resolve_in_force` (domain) decides *which* versions and amendments apply; this only looks up
the text. An amended provision is shown with the amending instrument's text and provenance, so
a citation points at the words that actually applied (INV-05, INV-08).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from financial_docs_copilot.domain.corpus import Provision
from financial_docs_copilot.domain.versioning import InForceResolution
from financial_docs_copilot.services.ingestion.crossrefs import strip_part


@dataclass(frozen=True)
class EffectiveProvision:
    provision: Provision  # the provision whose text applies (may belong to the amending version)
    amended_by_version_id: str | None
    needs_review: bool
    review_reason: str | None = None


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
    own = next(
        (p for p in provisions_by_version.get(version_id, ()) if strip_part(p.path) == key), None
    )
    if own is None:
        return None
    for unsure in entry.uncertain_amendments:
        if not unsure.target_paths or key in {strip_part(t) for t in unsure.target_paths}:
            return EffectiveProvision(own, None, needs_review=True, review_reason=unsure.reason)
    applied = [a for a in entry.amendments if strip_part(a.target_path) == key]
    if not applied:
        return EffectiveProvision(own, None, needs_review=False)
    latest = max(applied, key=lambda a: a.effective_on)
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
