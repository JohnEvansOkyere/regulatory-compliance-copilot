"""Obligation references used by the agent runtime (DATA_MODEL: Obligation)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.provenance import Provenance

Modality = Literal["shall", "shall_not", "may", "should"]
ObligationStatus = Literal["suggested", "verified", "rejected"]


class ObligationRef(DomainModel):
    obligation_id: str
    lineage_id: str
    version_id: str
    provision_id: str
    actor: str
    modality: Modality
    action: str
    status: ObligationStatus = "suggested"
    topic_tags: list[str] = Field(default_factory=list)
    provenance: Provenance
