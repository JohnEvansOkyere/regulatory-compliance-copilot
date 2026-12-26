"""Everything a node needs besides `CaseState`, injected once when the graph is built.

Nodes are pure functions of `(state, deps)` so they can be unit-tested with the scripted mock LLM,
fixture tools and no network (AGENTS.md §6).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from financial_docs_copilot.agents.config import AgentsConfig
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.ports.corpus_reader import CorpusReader
from financial_docs_copilot.ports.llm import LLMProvider
from financial_docs_copilot.services.prompts import PromptLibrary

# `single_shot` (one search, no grading, no retry) exists for the M4-AT9 comparison only.
ResearchMode = Literal["corrective", "single_shot"]


@dataclass(frozen=True)
class AgentDeps:
    """`corpus` is the same reader the tools use. Deterministic nodes read it directly (the
    citation verifier re-reads cited provisions on the as-of date, INV-08); agents reach it
    only through allow-listed tools (INV-10)."""

    config: AgentsConfig
    registry: ToolRegistry
    tracer: Tracer
    llm: LLMProvider
    clock: Clock
    corpus: CorpusReader
    segregation_of_duties: bool = True
    # Used to record exactly which prompt text a call used; the LLM adapter does the rendering.
    prompts: PromptLibrary | None = None
    research_mode: ResearchMode = "corrective"
