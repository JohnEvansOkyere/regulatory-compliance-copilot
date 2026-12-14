"""The compiled multi-agent graph (AGENTIC_DESIGN §2, ADR-004).

    START -> supervisor
    supervisor -> research | policy_analysis | monitoring | reporting | END
    research -> citation_verifier -> supervisor
    policy_analysis -> gap_analysis (Send, one branch per obligation) -> review_findings
    monitoring -> approve_tasks;  reporting -> approve_publication
    every HITL gate -> supervisor (or itself while awaiting a human)

`review_obligations` is defined in `hitl.py` and wired in M5 with obligation extraction.

Regenerate the diagram with `make graph`; a test fails when `docs/generated/graph.md` is stale.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from financial_docs_copilot.agents.deps import AgentDeps
from financial_docs_copilot.agents.hitl import make_gate, route_after_gate
from financial_docs_copilot.agents.nodes.citation_verifier import citation_verifier
from financial_docs_copilot.agents.nodes.common import contained
from financial_docs_copilot.agents.nodes.gap_analysis import GapBranch, fan_out, gap_analysis
from financial_docs_copilot.agents.nodes.monitoring import monitoring, route_after_monitoring
from financial_docs_copilot.agents.nodes.policy_analysis import policy_analysis
from financial_docs_copilot.agents.nodes.reporting import reporting, route_after_reporting
from financial_docs_copilot.agents.nodes.research import research
from financial_docs_copilot.agents.nodes.supervisor import route_from_supervisor, supervisor
from financial_docs_copilot.agents.state import CaseState
from financial_docs_copilot.domain.approvals import InterruptKind

CompiledGraph = CompiledStateGraph[Any, Any, Any, Any]

GATES: tuple[InterruptKind, ...] = ("review_findings", "approve_tasks", "approve_publication")

DIAGRAM_PATH = Path("docs/generated/graph.md")


def build_graph(
    deps: AgentDeps, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledGraph:
    graph: StateGraph[Any, Any, Any, Any] = StateGraph(CaseState)

    graph.add_node("supervisor", contained("supervisor", supervisor, deps))
    graph.add_node("research", contained("research", research, deps))
    graph.add_node("citation_verifier", contained("citation_verifier", citation_verifier, deps))
    graph.add_node("policy_analysis", contained("policy_analysis", policy_analysis, deps))
    graph.add_node(
        "gap_analysis", contained("gap_analysis", gap_analysis, deps), input_schema=GapBranch
    )
    graph.add_node("monitoring", contained("monitoring", monitoring, deps))
    graph.add_node("reporting", contained("reporting", reporting, deps))
    for kind in GATES:
        graph.add_node(kind, make_gate(kind, deps))

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        ["research", "policy_analysis", "monitoring", "reporting", END],
    )
    graph.add_edge("research", "citation_verifier")
    graph.add_edge("citation_verifier", "supervisor")
    graph.add_conditional_edges(
        "policy_analysis", fan_out, ["gap_analysis", "review_findings", "supervisor"]
    )
    graph.add_edge("gap_analysis", "review_findings")
    graph.add_conditional_edges(
        "monitoring", route_after_monitoring, ["approve_tasks", "supervisor"]
    )
    graph.add_conditional_edges(
        "reporting", route_after_reporting, ["approve_publication", "supervisor"]
    )
    for kind in GATES:
        graph.add_conditional_edges(kind, route_after_gate(kind), [kind, "supervisor"])

    return graph.compile(checkpointer=checkpointer)


def render_diagram() -> str:
    """The compiled graph as Markdown + Mermaid. Building needs no real dependencies."""
    mermaid = build_graph(cast(AgentDeps, None)).get_graph().draw_mermaid()
    return (
        "# Compiled agent graph\n\n"
        "Generated from `agents/graph.py` by `make graph`. Do not edit by hand.\n\n"
        f"```mermaid\n{mermaid.rstrip()}\n```\n"
    )


def main() -> None:
    DIAGRAM_PATH.parent.mkdir(parents=True, exist_ok=True)
    DIAGRAM_PATH.write_text(render_diagram(), encoding="utf-8")
    sys.stdout.write(f"wrote {DIAGRAM_PATH}\n")


if __name__ == "__main__":
    main()
