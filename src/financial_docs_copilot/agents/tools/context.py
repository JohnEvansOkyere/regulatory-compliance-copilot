"""What a tool gets besides its arguments.

`ToolContext` (tenant, principal, as-of date, run) is built by the runtime from `CaseState`, never
from model output, and injected by the registry. Tool argument schemas may not contain these
fields at all (INV-13, M1-AT5).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from financial_docs_copilot.agents.state import CaseState, QARequest
from financial_docs_copilot.domain.access import Principal
from financial_docs_copilot.ports.corpus_reader import CorpusReader
from financial_docs_copilot.ports.fixtures import FixtureSource
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService

# Names a tool's arguments must never contain: they are injected from the run context.
SCOPE_FIELDS: frozenset[str] = frozenset(
    {"tenant_id", "tenant", "principal", "user_id", "role", "as_of", "run_id"}
)


class ToolContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: str
    principal: Principal
    as_of: date
    run_id: str
    correlation_id: str | None = None
    # The instruments the caller limited this run to (empty: no limit). Enforced by the tools.
    instrument_scope: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _principal_in_tenant(self) -> Self:
        if self.principal.tenant_id != self.tenant_id:
            msg = "principal must belong to the context's tenant"
            raise ValueError(msg)
        return self

    @classmethod
    def from_state(cls, state: CaseState, correlation_id: str | None = None) -> ToolContext:
        return cls(
            tenant_id=state.tenant_id,
            principal=state.principal,
            as_of=state.as_of,
            run_id=str(state.run_id),
            correlation_id=correlation_id,
            instrument_scope=(
                tuple(state.request.instrument_ids) if isinstance(state.request, QARequest) else ()
            ),
        )

    def allowed_instruments(self, asked: Sequence[str]) -> list[str]:
        """What a search may cover: the caller's limit always wins over the model's request."""
        if not self.instrument_scope:
            return list(asked)
        return [i for i in asked if i in self.instrument_scope] or list(self.instrument_scope)

    def in_scope(self, instrument_id: str) -> bool:
        return not self.instrument_scope or instrument_id in self.instrument_scope


@dataclass(frozen=True)
class ToolDeps:
    """Backends the tools use. `corpus` is the ingested regulatory corpus (M2). `fixtures` holds
    placeholder data for tools whose services arrive later (obligation register M5, change
    analysis M7, tenant policies M6); its records point into the corpus by reference.
    `retrieval` is the M3 hybrid search; without it `search_provisions` falls back to the
    corpus reader's keyword stand-in."""

    fixtures: FixtureSource
    corpus: CorpusReader
    retrieval: RetrievalService | None = None
