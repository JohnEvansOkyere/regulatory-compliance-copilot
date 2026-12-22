# Milestones

Each file is a self-contained work package. A milestone is **done** only when every acceptance test (AT) in
its spec is covered by an automated test that passes (`make check`, plus `make test-integration` / `make eval` where marked),
and it has a learning notebook in [`notebooks/`](../../notebooks/README.md) that passes `make notebooks-check` (ADR-023).

The full six-agent graph exists from **M1**. Every later milestone replaces stubs with real capability, measured by evals.

| ID | Milestone | Delivers | Agent made real | ACs |
|---|---|---|---|---|
| [M0](M0_foundation.md) | Platform foundation | app factory, settings, redacting logs, errors, auth seam, health | — | — |
| [M1](M1_agent_runtime.md) | **Agent runtime skeleton** | `CaseState`, supervisor + 6 stub agents, tool registry, budgets, HITL, checkpoints, run API, traces | all wired (stubs) | AC-01, AC-15 |
| [M2](M2_corpus_ingestion.md) | Regulatory corpus ingestion | manifest, provision tree, definitions, cross-refs, versions, as-of resolution, synthetic regulator | — | AC-02, AC-03 |
| [M3](M3_hybrid_retrieval_evals.md) | Hybrid retrieval + eval harness | contextual units, FTS + pgvector, RRF, rerank, expansion, ablation report | — (tools) | AC-04, AC-05, AC-14 |
| [M4](M4_research_agent_qa.md) | **Module A: Knowledge Assistant** | corrective/multi-hop Research Agent, verifier, abstention, conflicts, multi-turn, streaming | Supervisor (qa), Research | AC-06..08 |
| [M5](M5_obligation_register.md) | Obligation register | extraction, span checks, lineage, HITL verification, obligation evals | Research (extraction tool) | AC-09 |
| [M6](M6_gap_analyzer.md) | **Module B: Policy Gap Analyzer** | policy ingestion, per-obligation fan-out, coverage judging, risk matrix, review | Policy Analysis, Gap Analysis | AC-10 |
| [M7](M7_change_analyzer.md) | **Module C: Change Analyzer** | provision/obligation diff, impact, draft tasks, source monitoring | Monitoring | AC-11 |
| [M8](M8_reporting.md) | Reporting | traceable reports, decision-language guard, export after approval | Reporting | AC-12 |
| [M9](M9_hardening.md) | Hardening | injection red-team, RLS, OTel, cost ledger, resilience, rate limits, pip-audit | — | AC-13..15 |
| [M10](M10_product_surface.md) | Product surface & demo | reviewer UI, MCP server, `make demo`, benchmark report, deploy | — | AC-16 |

Parallelisable: M5 can start once M3 is done, in parallel with M4.

## Spec template
```
# M<n> — <name>
Status · Depends on · Implements (FR/AC)
## Goal
## In scope / Out of scope
## Design
## Acceptance tests (M<n>-AT<k>: each maps to an automated test or eval gate)
## Verify
## Demo checkpoint
## Pitfalls for agents
```
