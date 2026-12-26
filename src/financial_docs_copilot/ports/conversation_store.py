"""Conversation persistence (INV-13). Every read and write is filtered by tenant *and* by the
person who started the conversation: a colleague's questions are as private as another bank's."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from financial_docs_copilot.domain.conversations import Conversation, ConversationTurn
from financial_docs_copilot.domain.evidence import AnswerDraft


class TurnConflict(Exception):
    """Another question took this position in the conversation, or used this idempotency key."""


class ConversationStore(Protocol):
    async def create(self, conversation: Conversation) -> None: ...

    async def get(
        self, tenant_id: str, user_id: str, conversation_id: str
    ) -> Conversation | None: ...

    async def turns(
        self, tenant_id: str, user_id: str, conversation_id: str
    ) -> Sequence[ConversationTurn]:
        """Oldest first."""
        ...

    async def add_turn(self, turn: ConversationTurn) -> None:
        """Raises `TurnConflict`. The caller has already checked who owns the conversation."""
        ...

    async def set_run(self, tenant_id: str, turn_id: str, run_id: str) -> None: ...

    async def set_answer(self, tenant_id: str, turn_id: str, answer: AnswerDraft) -> None:
        """Keeps the first answer: a turn's answer is never overwritten (INV-14)."""
        ...
