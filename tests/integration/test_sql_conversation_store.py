"""Postgres conversation store: tenant and owner filters, write-once answers (INV-13, INV-14)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import psycopg
import pytest

from financial_docs_copilot.adapters.persistence.conversation_store import SqlConversationStore
from financial_docs_copilot.adapters.persistence.run_store import SqlRunStore
from financial_docs_copilot.domain.conversations import Conversation, ConversationTurn
from financial_docs_copilot.domain.evidence import AnswerDraft
from financial_docs_copilot.ports.conversation_store import TurnConflict

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
NOW = datetime(2026, 6, 30, 9, 0, tzinfo=UTC)


def _turn(conversation: str, tenant: str, seq: int, key: str) -> ConversationTurn:
    return ConversationTurn(
        turn_id=f"turn-{uuid4()}",
        conversation_id=conversation,
        tenant_id=tenant,
        seq=seq,
        question="How long?",
        request_hash="0" * 64,
        as_of=date(2026, 6, 30),
        idempotency_key=key,
        created_at=NOW,
    )


async def test_scoping_order_and_write_once(database_url: str) -> None:
    runs = SqlRunStore.from_url(database_url)
    store = SqlConversationStore(runs.engine)
    try:
        cid = f"conv-{uuid4()}"
        conversation = Conversation(
            conversation_id=cid, tenant_id="tenant-a", created_by="ama", created_at=NOW
        )
        await store.create(conversation)
        assert await store.get("tenant-a", "ama", cid) == conversation
        assert await store.get("tenant-b", "ama", cid) is None
        assert await store.get("tenant-a", "kofi", cid) is None

        first = _turn(cid, "tenant-a", 1, "k1")
        await store.add_turn(first)
        await store.add_turn(_turn(cid, "tenant-a", 2, "k2"))
        for clash in (_turn(cid, "tenant-a", 2, "k3"), _turn(cid, "tenant-a", 3, "k1")):
            with pytest.raises(TurnConflict):
                await store.add_turn(clash)
        assert [t.seq for t in await store.turns("tenant-a", "ama", cid)] == [1, 2]
        assert await store.turns("tenant-a", "kofi", cid) == []
        assert await store.turns("tenant-b", "ama", cid) == []

        answer = AnswerDraft(abstained=True, abstention_reason="insufficient_evidence")
        await store.set_answer("tenant-b", first.turn_id, answer)  # another tenant: no effect
        assert (await store.turns("tenant-a", "ama", cid))[0].answer is None
        await store.set_answer("tenant-a", first.turn_id, answer)
        await store.set_answer("tenant-a", first.turn_id, AnswerDraft(abstained=True))
        assert (await store.turns("tenant-a", "ama", cid))[0].answer == answer
    finally:
        await runs.aclose()


async def test_a_turn_cannot_join_another_tenants_conversation(database_url: str) -> None:
    runs = SqlRunStore.from_url(database_url)
    store = SqlConversationStore(runs.engine)
    try:
        cid = f"conv-{uuid4()}"
        await store.create(
            Conversation(conversation_id=cid, tenant_id="tenant-a", created_by="u", created_at=NOW)
        )
        with pytest.raises(Exception, match="fk_conversation_turns_conversation") as error:
            await store.add_turn(_turn(cid, "tenant-b", 1, "k"))
        assert isinstance(error.value.__cause__, psycopg.errors.ForeignKeyViolation)
    finally:
        await runs.aclose()
