"""Shared base for domain models: strict, immutable, no silent extra fields (INV-07)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class DomainModel(BaseModel):
    """Frozen and `extra="forbid"`, so a stray or misspelt field is an error, never ignored."""

    model_config = ConfigDict(frozen=True, extra="forbid")
