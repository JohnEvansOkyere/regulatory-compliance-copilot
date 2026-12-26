"""Asking questions in a conversation (M4: `POST /conversations/{id}/ask`).

Each question is one agent run. The conversation only supplies earlier turns, so a follow-up can
be understood; evidence and citations never carry over from one question to the next (FR-04).

Order of writes: the turn is reserved first (one question at a time per conversation), then the
run starts, then the turn learns its run and finally its answer. If the process dies in between,
the answer is read back from the run's checkpoint the next time it is needed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from financial_docs_copilot.agents.runner import Runner, RunNotFound, RunView
from financial_docs_copilot.agents.state import QARequest, Turn
from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.core.ids import IdGenerator
from financial_docs_copilot.domain.access import Principal
from financial_docs_copilot.domain.conversations import Conversation, ConversationTurn
from financial_docs_copilot.domain.evidence import AnswerDraft
from financial_docs_copilot.domain.runs import TERMINAL_RUN_STATUSES
from financial_docs_copilot.ports.conversation_store import ConversationStore, TurnConflict

RUN_FAILED = "run_failed"
# A turn that never got a run (the process died while starting it) stops blocking after this.
STARTING_GRACE = timedelta(seconds=30)


class ConversationNotFound(Exception):
    pass


class ConversationBusy(Exception):
    """The previous question is still being answered."""


class KeyReused(Exception):
    """The idempotency key was used in this conversation for a different question."""


@dataclass(frozen=True)
class Asked:
    turn: ConversationTurn
    run_id: str
    created: bool


def answer_text(answer: AnswerDraft) -> str:
    if answer.short_answer:
        return answer.short_answer
    if answer.claims:
        return " ".join(claim.statement for claim in answer.claims)
    return "No verifiable answer."


def final_answer(view: RunView) -> AnswerDraft:
    """A finished run's answer. A failed run reads as "no answer", never as a partial one: its
    draft may not have been verified. A run that is still going has no answer yet, whatever its
    checkpoint holds (INV-08)."""
    if view.run.status not in TERMINAL_RUN_STATUSES:
        raise ConversationBusy
    if view.run.status == "failed" or view.state is None or view.state.answer is None:
        return AnswerDraft(
            abstained=True,
            abstention_reason=RUN_FAILED,
            needs_human_review=True,
            follow_up_required=True,
        )
    return view.state.answer


def _request_hash(request: QARequest, as_of: date) -> str:
    payload = json.dumps(
        [request.question, sorted(request.instrument_ids), as_of.isoformat()], sort_keys=True
    )
    return hashlib.sha256(payload.encode()).hexdigest()


class ConversationService:
    def __init__(
        self, store: ConversationStore, runner: Runner, clock: Clock, ids: IdGenerator
    ) -> None:
        self._store = store
        self._runner = runner
        self._clock = clock
        self._ids = ids

    async def start(self, principal: Principal) -> Conversation:
        conversation = Conversation(
            conversation_id=f"conv-{self._ids.new_id()}",
            tenant_id=principal.tenant_id,
            created_by=principal.user_id,
            created_at=self._clock.now(),
        )
        await self._store.create(conversation)
        return conversation

    async def ask(
        self,
        principal: Principal,
        conversation_id: str,
        request: QARequest,
        *,
        as_of: date | None,
        idempotency_key: str | None,
    ) -> Asked:
        """Start answering. The caller then waits for, or streams, the run."""
        tenant, user = principal.tenant_id, principal.user_id
        if await self._store.get(tenant, user, conversation_id) is None:
            raise ConversationNotFound
        day = as_of or self._clock.now().date()
        digest = _request_hash(request, day)
        turns = await self._store.turns(tenant, user, conversation_id)

        for turn in turns:
            if idempotency_key is not None and turn.idempotency_key == idempotency_key:
                if turn.request_hash != digest:
                    raise KeyReused
                if turn.run_id is None:
                    raise ConversationBusy
                return Asked(turn=turn, run_id=turn.run_id, created=False)

        history = await self._history(principal, turns)
        turn = ConversationTurn(
            turn_id=f"turn-{self._ids.new_id()}",
            conversation_id=conversation_id,
            tenant_id=tenant,
            seq=len(turns) + 1,
            question=request.question,
            request_hash=digest,
            as_of=day,
            idempotency_key=idempotency_key or f"auto-{self._ids.new_id()}",
            created_at=self._clock.now(),
        )
        try:
            await self._store.add_turn(turn)
        except TurnConflict:
            raise ConversationBusy from None
        run, _ = await self._runner.launch(
            principal,
            request,
            as_of=day,
            idempotency_key=f"conversation:{turn.turn_id}",
            history=history,
        )
        await self._store.set_run(tenant, turn.turn_id, run.run_id)
        return Asked(turn=turn, run_id=run.run_id, created=True)

    async def finish(self, principal: Principal, asked: Asked) -> RunView:
        """Wait for the run and keep its answer with the turn. Raises `ConversationBusy` if the
        run belongs to another process and hasn't finished."""
        view = await self._runner.wait(principal, asked.run_id)
        await self._store.set_answer(principal.tenant_id, asked.turn.turn_id, final_answer(view))
        return view

    async def _history(self, principal: Principal, turns: Sequence[ConversationTurn]) -> list[Turn]:
        out: list[Turn] = []
        for turn in turns:
            answer = turn.answer or await self._recover(principal, turn)
            out.append(Turn(turn_id=f"{turn.turn_id}-q", role="user", text=turn.question))
            out.append(
                Turn(
                    turn_id=f"{turn.turn_id}-a",
                    role="assistant",
                    text=answer_text(answer),
                    claim_ids=[c.claim_id for c in answer.claims],
                )
            )
        return out

    async def _recover(self, principal: Principal, turn: ConversationTurn) -> AnswerDraft:
        """The answer of a turn whose caller left before it was stored."""
        if turn.run_id is None:
            if self._clock.now() - turn.created_at < STARTING_GRACE:
                raise ConversationBusy
            return AnswerDraft(abstained=True, abstention_reason=RUN_FAILED)
        try:
            view = await self._runner.view(principal, turn.run_id)
        except RunNotFound:
            return AnswerDraft(abstained=True, abstention_reason=RUN_FAILED)
        answer = final_answer(view)
        await self._store.set_answer(principal.tenant_id, turn.turn_id, answer)
        return answer
