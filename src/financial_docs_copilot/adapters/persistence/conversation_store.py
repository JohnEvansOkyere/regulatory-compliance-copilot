"""`ConversationStore` on Postgres. Tenant and owner are in every WHERE clause (INV-13)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from financial_docs_copilot.adapters.persistence.tables import conversation_turns, conversations
from financial_docs_copilot.domain.conversations import Conversation, ConversationTurn
from financial_docs_copilot.domain.evidence import AnswerDraft
from financial_docs_copilot.ports.conversation_store import TurnConflict


def _turn(row: Any) -> ConversationTurn:
    return ConversationTurn(
        turn_id=row.id,
        conversation_id=row.conversation_id,
        tenant_id=row.tenant_id,
        seq=row.seq,
        question=row.question,
        request_hash=row.request_hash,
        as_of=row.as_of,
        idempotency_key=row.idempotency_key,
        created_at=row.created_at,
        run_id=row.run_id,
        answer=None if row.answer_json is None else AnswerDraft.model_validate(row.answer_json),
    )


class SqlConversationStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create(self, conversation: Conversation) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(conversations).values(
                    id=conversation.conversation_id,
                    tenant_id=conversation.tenant_id,
                    created_by=conversation.created_by,
                    created_at=conversation.created_at,
                )
            )

    async def get(self, tenant_id: str, user_id: str, conversation_id: str) -> Conversation | None:
        c = conversations.c
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(conversations).where(
                        c.tenant_id == tenant_id,
                        c.created_by == user_id,
                        c.id == conversation_id,
                    )
                )
            ).first()
        if row is None:
            return None
        return Conversation(
            conversation_id=row.id,
            tenant_id=row.tenant_id,
            created_by=row.created_by,
            created_at=row.created_at,
        )

    async def turns(
        self, tenant_id: str, user_id: str, conversation_id: str
    ) -> Sequence[ConversationTurn]:
        t = conversation_turns.c
        query = (
            select(conversation_turns)
            .join(conversations, conversations.c.id == t.conversation_id)
            .where(
                t.tenant_id == tenant_id,
                conversations.c.tenant_id == tenant_id,
                conversations.c.created_by == user_id,
                t.conversation_id == conversation_id,
            )
            .order_by(t.seq)
        )
        async with self._engine.connect() as conn:
            return [_turn(row) for row in await conn.execute(query)]

    async def add_turn(self, turn: ConversationTurn) -> None:
        try:
            async with self._engine.begin() as conn:
                await conn.execute(
                    insert(conversation_turns).values(
                        id=turn.turn_id,
                        conversation_id=turn.conversation_id,
                        tenant_id=turn.tenant_id,
                        seq=turn.seq,
                        question=turn.question,
                        request_hash=turn.request_hash,
                        as_of=turn.as_of,
                        idempotency_key=turn.idempotency_key,
                        created_at=turn.created_at,
                    )
                )
        except IntegrityError as exc:
            if "uq_conversation_turns" in str(exc.orig):
                raise TurnConflict from None
            raise

    async def set_run(self, tenant_id: str, turn_id: str, run_id: str) -> None:
        await self._set_once(tenant_id, turn_id, "run_id", run_id)

    async def set_answer(self, tenant_id: str, turn_id: str, answer: AnswerDraft) -> None:
        await self._set_once(tenant_id, turn_id, "answer_json", answer.model_dump(mode="json"))

    async def _set_once(self, tenant_id: str, turn_id: str, column: str, value: Any) -> None:
        t = conversation_turns.c
        async with self._engine.begin() as conn:
            await conn.execute(
                update(conversation_turns)
                .where(t.tenant_id == tenant_id, t.id == turn_id, t[column].is_(None))
                .values({column: value})
            )
