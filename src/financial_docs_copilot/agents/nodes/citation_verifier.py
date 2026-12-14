"""Citation verifier (deterministic node, not an agent; INV-08).

Delegates to `services.citation_verification`. If no claim survives, the answer abstains.
"""

from __future__ import annotations

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import Update
from financial_docs_copilot.agents.state import CaseState, Turn
from financial_docs_copilot.services.citation_verification import verify_citations


async def citation_verifier(state: CaseState, deps: AgentDeps) -> Update:
    if state.answer is None:
        return {}
    result = verify_citations(state.answer, state.evidence)
    answer = result.answer
    text = " ".join(claim.statement for claim in answer.claims) or "No verifiable answer."
    turn = Turn(
        turn_id=f"turn-{len(state.conversation) + 1}",
        role="assistant",
        text=text,
        claim_ids=[claim.claim_id for claim in answer.claims],
    )
    return {
        "answer": answer,
        "evidence": result.evidence,
        "conversation": [*state.conversation, turn],
    }
