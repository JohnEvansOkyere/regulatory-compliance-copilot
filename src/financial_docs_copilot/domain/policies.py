"""References to tenant policy segments (DATA_MODEL: PolicySegment).

Only IDs and locations: policy *text* is tenant-private and stays out of run state, step
records and logs (INV-13, INV-15). Agents fetch text through tenant-scoped tools when needed.
"""

from __future__ import annotations

from pydantic import Field

from financial_docs_copilot.domain._base import DomainModel


class PolicySegmentRef(DomainModel):
    segment_id: str
    policy_id: str
    path: str
    heading: str | None = None
    page: int | None = Field(default=None, ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    topic_tags: list[str] = Field(default_factory=list)
    candidate_for_obligation_ids: list[str] = Field(default_factory=list)
