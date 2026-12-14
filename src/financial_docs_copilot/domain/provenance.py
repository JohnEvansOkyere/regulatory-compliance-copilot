"""Provenance carried by every claim, obligation, finding and change (INV-05)."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from financial_docs_copilot.domain._base import DomainModel


class Provenance(DomainModel):
    """Where a piece of evidence came from, down to character offsets, and what produced it."""

    instrument_id: str
    version_id: str
    provision_id: str
    provision_path: str = Field(description="Normalised path, e.g. 'Part II > s.12 > (3)(b)'")
    page: int | None = Field(default=None, ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    parser: str | None = None
    model: str | None = None
    prompt_version: str | None = None

    @model_validator(mode="after")
    def _offsets_ordered(self) -> Self:
        if self.char_end < self.char_start:
            msg = "char_end must be >= char_start"
            raise ValueError(msg)
        return self
