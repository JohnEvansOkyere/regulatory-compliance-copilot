"""Conversations and their turns (DATA_MODEL: tenant plane; M4).

A conversation belongs to one person in one institution. Each turn points at the agent run that
answered it and keeps the final answer, so a follow-up question can be understood later.
"""

from __future__ import annotations

from datetime import date

from pydantic import AwareDatetime, Field

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.evidence import AnswerDraft


class Conversation(DomainModel):
    conversation_id: str
    tenant_id: str
    created_by: str
    created_at: AwareDatetime


class ConversationTurn(DomainModel):
    turn_id: str
    conversation_id: str
    tenant_id: str
    seq: int = Field(ge=1)
    question: str
    request_hash: str  # question, date and scope: tells a replay from a reused key
    as_of: date
    idempotency_key: str
    created_at: AwareDatetime
    run_id: str | None = None
    answer: AnswerDraft | None = None  # set once, when the run ends
