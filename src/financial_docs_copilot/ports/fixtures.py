"""Read-only fixture data for the M1 stub tools.

Real retrieval and storage services replace this from M2 onward. Tenant data is reachable only
through `tenant(...)`, which needs the tenant ID, and that ID always comes from the injected tool
context, never from the model (INV-13).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from pydantic import JsonValue

Record = Mapping[str, JsonValue]


class FixtureSource(Protocol):
    def public(self, collection: str) -> Sequence[Record]:
        """Shared, read-only regulatory data."""
        ...

    def tenant(self, collection: str, tenant_id: str) -> Sequence[Record]:
        """Tenant-private data for exactly one tenant."""
        ...
