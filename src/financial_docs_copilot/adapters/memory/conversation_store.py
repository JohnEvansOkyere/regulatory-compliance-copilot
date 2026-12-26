"""In-memory `ConversationStore` for tests and `CHECKPOINTER=memory`. Same filters as Postgres."""

from __future__ import annotations

from collections.abc import Sequence

from financial_docs_copilot.domain.conversations import Conversation, ConversationTurn
from financial_docs_copilot.domain.evidence import AnswerDraft
from financial_docs_copilot.ports.conversation_store import TurnConflict


class InMemoryConversationStore:
    def __init__(self) -> None:
        self._conversations: dict[str, Conversation] = {}
        self._turns: dict[str, ConversationTurn] = {}

    async def create(self, conversation: Conversation) -> None:
        self._conversations[conversation.conversation_id] = conversation

    async def get(self, tenant_id: str, user_id: str, conversation_id: str) -> Conversation | None:
        found = self._conversations.get(conversation_id)
        if found is None or (found.tenant_id, found.created_by) != (tenant_id, user_id):
            return None
        return found

    async def turns(
        self, tenant_id: str, user_id: str, conversation_id: str
    ) -> Sequence[ConversationTurn]:
        if await self.get(tenant_id, user_id, conversation_id) is None:
            return []
        mine = [t for t in self._turns.values() if t.conversation_id == conversation_id]
        return sorted(mine, key=lambda t: t.seq)

    async def add_turn(self, turn: ConversationTurn) -> None:
        for other in self._turns.values():
            if other.conversation_id == turn.conversation_id and (
                other.seq == turn.seq or other.idempotency_key == turn.idempotency_key
            ):
                raise TurnConflict
        self._turns[turn.turn_id] = turn

    def _mine(self, tenant_id: str, turn_id: str) -> ConversationTurn | None:
        turn = self._turns.get(turn_id)
        return turn if turn is not None and turn.tenant_id == tenant_id else None

    async def set_run(self, tenant_id: str, turn_id: str, run_id: str) -> None:
        turn = self._mine(tenant_id, turn_id)
        if turn is not None and turn.run_id is None:
            self._turns[turn_id] = turn.model_copy(update={"run_id": run_id})

    async def set_answer(self, tenant_id: str, turn_id: str, answer: AnswerDraft) -> None:
        turn = self._mine(tenant_id, turn_id)
        if turn is not None and turn.answer is None:
            self._turns[turn_id] = turn.model_copy(update={"answer": answer})
