"""Retrieval units, requests, results and traces (RAG_DESIGN §1.4, §2; M3).

Retrieval only finds evidence; it never writes answers. Every score here is a *rank signal*
for ordering (BM25, cosine, RRF, cross-encoder), never a confidence, and is not shown to users
as one (INV-09).

A unit's `text` is the verbatim slice of canonical text that `char_start`/`char_end` point at
(INV-05). The contextual header is used only to build what is indexed (`index_text`): it is
data from the document, never an instruction (INV-03), and it never reaches a prompt.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.evidence import EvidenceItem


class UnitStrategy(StrEnum):
    """How text is cut into retrieval units (the "unit" axis of the M3 ablation)."""

    FIXED = "fixed"  # fixed-size token windows over the canonical text, ignoring structure
    PROVISION = "provision"  # one unit per provision's own text (split only over budget)
    PROVISION_HEADER = "provision_header"  # as PROVISION, indexed with a contextual header


class Visibility(StrEnum):
    PUBLIC = "public"  # the shared regulatory corpus (read-only for every tenant)
    TENANT = "tenant"  # tenant-private (policies): visible only to its own tenant (INV-13)


class RetrievalUnit(DomainModel):
    id: str
    strategy: UnitStrategy
    visibility: Visibility = Visibility.PUBLIC
    tenant_id: str | None = None
    instrument_id: str
    version_id: str
    # The provision the unit belongs to. A FIXED window that spans several provisions names
    # the one it overlaps most; `provision_ids` lists all of them.
    provision_id: str
    provision_ids: tuple[str, ...]
    path: str
    ref_path: str = Field(description="`path` without its Part prefix: how references cite it")
    page: int | None = Field(default=None, ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    part: int = Field(default=0, ge=0, description="Index of the piece when a unit is split")
    text: str = Field(description="Verbatim canonical text, char_start..char_end")
    header: str | None = Field(default=None, description="Contextual header (index only)")
    content_hash: str

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.char_end < self.char_start:
            msg = "char_end must be >= char_start"
            raise ValueError(msg)
        if (self.visibility is Visibility.TENANT) != (self.tenant_id is not None):
            msg = "tenant units need a tenant_id and public units must not have one"
            raise ValueError(msg)
        if self.provision_id not in self.provision_ids:
            msg = "provision_id must be one of provision_ids"
            raise ValueError(msg)
        return self

    @property
    def index_text(self) -> str:
        """What the lexical and dense indexes see."""
        return f"{self.header}\n{self.text}" if self.header else self.text


def within_reference(ref_path: str, target: str) -> bool:
    """`ref_path` is the cited provision or inside it: 's.3 > (2)(a)' is within 's.3',
    's.3 > (2)' and 's.3 > (2)(a)', but not within 's.30'."""
    return ref_path == target or ref_path.startswith((f"{target} > ", f"{target}("))


class RetrieverKind(StrEnum):
    LEXICAL = "lexical"
    DENSE = "dense"
    HYBRID = "hybrid"  # lexical + dense, fused with RRF


class ExpansionKind(StrEnum):
    NONE = "none"
    GLOSSARY = "glossary"  # acronym/term expansion from config/glossary.yaml
    # multi-query and HyDE need an LLM; they are measured from M4 (M3 plan, assumption 4)


class RetrievalConfig(DomainModel):
    strategy: UnitStrategy = UnitStrategy.PROVISION_HEADER
    retriever: RetrieverKind = RetrieverKind.HYBRID
    expansion: ExpansionKind = ExpansionKind.GLOSSARY
    rerank: bool = False
    reference_lookup: bool = True
    context: bool = True
    top_k: int = Field(default=10, ge=1, le=50)
    candidates: int = Field(default=50, ge=1, le=500, description="Per-retriever top-k")
    rrf_k: int = Field(default=60, ge=1)
    rerank_top_n: int = Field(default=20, ge=1, le=200)
    max_context_items: int = Field(default=8, ge=0, le=50)


class RetrievalRequest(DomainModel):
    query: str = Field(min_length=1, max_length=2000)
    as_of: date
    tenant_id: str
    instrument_ids: tuple[str, ...] = ()
    config: RetrievalConfig = Field(default_factory=RetrievalConfig)


EvidenceRole = Literal["hit", "definition", "cross_reference"]


class RetrievedEvidence(DomainModel):
    """One evidence item with why it was included. `rank` orders hits (1 = first); context
    items carry the rank of the hit that brought them in."""

    evidence: EvidenceItem
    role: EvidenceRole
    rank: int = Field(ge=1)
    unit_id: str | None = None
    heading: str | None = Field(default=None, description="The provision's own heading")
    breadcrumb: tuple[str, ...] = Field(
        default=(), description="Ancestor labels and headings, outermost first"
    )
    via: str | None = Field(default=None, description="Context: the hit's provision ID")
    matched_reference: str | None = Field(
        default=None, description="Set when found by direct provision-reference lookup"
    )


class StageTrace(DomainModel):
    """One pipeline stage: what it produced (IDs and counts only, INV-15) and how long."""

    stage: str
    latency_ms: float = Field(ge=0)
    unit_ids: tuple[str, ...] = ()
    count: int = Field(default=0, ge=0)
    detail: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class RetrievalTrace(DomainModel):
    """Per-stage record of one search. Holds the query's hash and length, not its text:
    a question may quote tenant policy (INV-15)."""

    trace_id: str
    query_sha256: str
    query_chars: int
    as_of: date
    tenant_id: str
    config: RetrievalConfig
    embedding_model: str | None
    reranker_model: str | None
    stages: tuple[StageTrace, ...]
    total_latency_ms: float = Field(ge=0)


class RetrievalResult(DomainModel):
    hits: tuple[RetrievedEvidence, ...]
    context: tuple[RetrievedEvidence, ...]
    trace: RetrievalTrace
