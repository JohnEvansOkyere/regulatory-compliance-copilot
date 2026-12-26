"""Citation verifier (deterministic node, not an agent; INV-08).

Re-reads every cited provision from the corpus on the run's as-of date. Evidence counts as
current only if the corpus still serves the same provision, version and text on that date; then
`services.citation_verification` checks the claims. If no claim survives, the answer abstains.
"""

from __future__ import annotations

from datetime import date

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.nodes.common import Update
from financial_docs_copilot.agents.state import CaseState, Turn
from financial_docs_copilot.domain.evidence import AnswerDraft, EvidenceItem
from financial_docs_copilot.ports.corpus_reader import CorpusReader
from financial_docs_copilot.services.citation_verification import verify_citations
from financial_docs_copilot.services.injection import tainted_from


async def current_evidence_ids(
    corpus: CorpusReader, evidence: list[EvidenceItem], answer: AnswerDraft, as_of: date
) -> set[str]:
    """IDs of the cited evidence items whose provision reads the same on `as_of` (INV-06)."""
    cited = {c.evidence_id for claim in answer.claims for c in claim.citations}
    current: set[str] = set()
    for item in evidence:
        if item.evidence_id not in cited:
            continue
        p = item.provenance
        view = await corpus.provision(p.provision_id, as_of)
        if (
            view is not None
            and view.provision_id == p.provision_id
            and view.version_id == p.version_id
            and view.text == item.text
        ):
            current.add(item.evidence_id)
    return current


def _turn_text(answer: AnswerDraft) -> str:
    if answer.claims:
        return " ".join(claim.statement for claim in answer.claims)
    return answer.short_answer or "No verifiable answer."


async def citation_verifier(state: CaseState, deps: AgentDeps) -> Update:
    if state.answer is None:
        return {}
    current = await current_evidence_ids(deps.corpus, state.evidence, state.answer, state.as_of)
    for item in state.evidence:
        if tainted_from(item.text) is not None:  # its quotes are refused; leave a trail (T2)
            await deps.tracer.audit(
                tenant_id=state.tenant_id,
                actor_type="system",
                actor_id="citation_verifier",
                event_type="injection.suspected",
                entity_type="provision",
                entity_id=item.provenance.provision_id,
                run_id=str(state.run_id),
                payload={"version_id": item.provenance.version_id},
            )
    result = verify_citations(state.answer, state.evidence, current_ids=current)
    answer = result.answer
    if answer.conflicts or answer.needs_human_review:
        answer = answer.model_copy(update={"follow_up_required": True})
    turn = Turn(
        turn_id=f"turn-{len(state.conversation) + 1}",
        role="assistant",
        text=_turn_text(answer),
        claim_ids=[claim.claim_id for claim in answer.claims],
    )
    return {
        "answer": answer,
        "evidence": result.evidence,
        "conversation": [*state.conversation, turn],
    }
