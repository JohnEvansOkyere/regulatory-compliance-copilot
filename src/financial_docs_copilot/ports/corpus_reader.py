"""What the agent tools read from the regulatory corpus (INV-16).

Every method takes the run's as-of date and returns only provisions that apply on that date
(INV-06): the implementation decides with `resolve_in_force`, never the caller or a model.
Two implementations exist: the M1 JSON fixtures, and the ingested knowledge store (M2).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class ProvisionView:
    provision_id: str
    instrument_id: str
    version_id: str
    path: str
    heading: str | None
    text: str
    page: int | None
    char_start: int
    char_end: int


@dataclass(frozen=True)
class ProvisionRef:
    provision_id: str
    path: str
    heading: str | None


@dataclass(frozen=True)
class DefinitionView:
    term: str
    provision_id: str
    text: str


@dataclass(frozen=True)
class ReferenceView:
    raw_text: str
    to_provision_id: str | None
    resolved: bool


@dataclass(frozen=True)
class SearchHitView:
    provision: ProvisionView
    rank: int


class CorpusReader(Protocol):
    async def provision(self, provision_id: str, as_of: date) -> ProvisionView | None:
        """The text that applies on `as_of` (an amended provision returns the amending text,
        with the amending provision's IDs). None if not in force or unknown."""
        ...

    async def ancestors(self, provision_id: str, as_of: date) -> Sequence[ProvisionRef]:
        """Parents, nearest first."""
        ...

    async def definitions(
        self, term: str, instrument_id: str | None, as_of: date
    ) -> Sequence[DefinitionView]: ...

    async def cross_references(self, provision_id: str, as_of: date) -> Sequence[ReferenceView]: ...

    async def search(
        self, query: str, instrument_ids: Sequence[str], top_k: int, as_of: date
    ) -> Sequence[SearchHitView]:
        """Keyword stand-in until M3 hybrid retrieval. Ranks are positions, not scores."""
        ...
