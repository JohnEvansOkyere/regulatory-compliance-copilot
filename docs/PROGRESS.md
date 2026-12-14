# Progress — shared memory between sessions

Agents: read this first and update it last (AGENTS.md §2). Record only **observed** results.
What's *built* is tracked here, and what's *understood* is tracked in [LEARNING_PATH.md](LEARNING_PATH.md).

## Current state
- **Active milestone:** [M1 — Agent runtime skeleton](milestones/M1_agent_runtime.md)
- **Last updated:** 2026-12-14
- **Latest:** M1 implementation complete (slices 1–3, 2026-12-14): every M1 acceptance test is automated and passing (`make check`: 239 passed; `make test-integration`: 4 passed on Postgres). It isn't closed yet: `/close-milestone` (independent security and RAG-eval reviews) is next.
- **Baseline:** the repo has been re-scoped to **RegComply GH** (a Regulatory Compliance Copilot). Specs, the agent design, and milestones are written. Tooling (uv, ruff, mypy strict, pytest, CI, Makefile) and the architecture fitness tests are in place, and `make check` passes. No application code yet.

## Milestone status
| ID | Name | Status | Date | Evidence |
|---|---|---|---|---|
| M0 | Platform foundation | ✅ | 2026-12-14 | M0-AT1…AT8 automated and passing (`make check`: 64 passed, 0 failed); `/health` checked live with uvicorn + curl |
| M1 | Agent runtime skeleton (6 agents wired) | 🟨 | 2026-12-14 | AT1–AT11 automated and passing (AT7 on Postgres); live run verified via uvicorn + curl. Awaiting `/close-milestone` reviews |
| M2 | Regulatory corpus ingestion | ⬜ | | |
| M3 | Hybrid retrieval + eval harness | ⬜ | | |
| M4 | Module A: Knowledge Assistant | ⬜ | | |
| M5 | Obligation register | ⬜ | | |
| M6 | Module B: Gap Analyzer | ⬜ | | |
| M7 | Module C: Change Analyzer | ⬜ | | |
| M8 | Reporting | ⬜ | | |
| M9 | Hardening | ⬜ | | |
| M10 | Product surface & demo | ⬜ | | |

Legend: ⬜ not started · 🟨 in progress · ✅ done (all ATs automated and passing) · ⛔ blocked

## Owner actions (can't be delegated to coding agents)
- [x] Draft corpus manifest: 10 official documents downloaded and hashed (2026-12-14).
- [ ] **Verify `data/corpus/manifest.yaml`** against each PDF, flip `verified: true`, and resolve the `unverified:` notes (needed by M2).
- [ ] Obtain the 6 `pending:` documents from official sources (Act 843, Act 987, 2018 CISD, Dec 2022 AML/CFT&P guideline, June 2022 Ghana Card SGN, the draft DP Bill).
- [ ] Check reuse terms on bog.gov.gh / fic.gov.gh / dataprotection.org.gh.
- [ ] Book 3–5 discovery conversations with compliance staff at fintechs and MFIs (see PRODUCT_BRIEF §Validation plan).

## Measured results
_None yet (M0 has no eval metrics). Link committed reports in `evals/reports/`. Never paste targets as results._

## Known gaps / tech debt
- `starlette.testclient` warns that `httpx` is deprecated in favour of `httpx2`. Harmless for now; revisit when upgrading test deps.
- Dev Postgres now listens on host port **5433** (5432 was taken by another local Postgres). CI still uses 5432 on its own runner. A developer `.env` created before this change must update `DATABASE_URL` to `:5433`.
- M1 slice 2: the supervisor classifies QA intent but doesn't decompose multi-part questions yet (`decompose_question` is allow-listed; used in M4).
- M1 slice 2: `review_obligations` is implemented (payload + checks, unit-tested) but wired into the graph only in M5 (ADR-011).
- M1 slice 2: the citation verifier checks exact substring + existence; the explicit in-force/version check arrives in M4 (M1 evidence already comes from as-of-filtered tools).
- M1 slice 3: if a crash interrupts a node mid-execution, its already-recorded steps may be recorded again when the node re-runs (not at interrupts; ADR-012).
- M1 slice 3: SSE history is per process. After a restart `/events` reports only the stored status.
- M1 slice 3: `latency_ms` is 0 for fixture tools (they finish in under 0.5 ms). Real tools measure real latency.
- M1 slice 3: correlation IDs aren't yet passed from the HTTP request into tool context or audit events of background runs.
- M1 slice 1: token budgets inside one tool loop are checked when the loop returns, not per turn (ADR-010). Steps and time are checked per call.
- M1 slice 1: budgets not given in AGENTIC_DESIGN §4 (most step and time limits) are marked "(M1 default)" in `config/agents.yaml`. Tune them from measurements.
- M1 slice 1: prompt IDs in `config/agents.yaml` are pinned, but the prompt files don't exist yet. They arrive with each agent's real implementation (M4+).
- Uvicorn's own access log isn't routed through structlog/redaction. It logs only method, path and status, but should be unified (NFR-OBS) when request logging is added.

## Backlog
- Tool argument size limits beyond the per-field ones (e.g. list lengths) once real services land.
- Makefile `eval` target message says the harness arrives in M5; AGENTS.md says M3. `evals/__main__.py` placeholder now prints M3. Align the Makefile text.

## Session log
| Date | Milestone | Summary | Commit |
|---|---|---|---|
| 2026-12-14 | — | Re-scoped starter pack to the Regulatory Compliance Copilot; agent-ready structure | |
| 2026-12-14 | M0 | Settings, redacting logs, correlation IDs, error envelope, Principal/roles/dev tokens, Clock/Ids, health endpoints, layer packages. `make check` green; `/health` verified live. Contract: added `bad_request`/`method_not_allowed` and the unknown-code rule (ADR-009, owner-approved) | 54e0e58 |
| 2026-12-14 | M1 (slice 1/3) | `CaseState` + reducers, domain models (`Role`/`Principal` moved to `domain.access`), `config/agents.yaml` + fail-fast loader (wired into app startup), 17 typed stub tools on synthetic fixtures, `ToolRegistry` (allow-list, role, read-only, injected scope, audited refusals, retry), budgets, `ScriptedMockLLM`, validate→retry→human-review helper, AT10 architecture test. Added `pyyaml` (owner-approved). ADR-010. `make check`: 164 passed | f9da52c |
| 2026-12-14 | M1 (slice 2/3) | Supervisor + research, citation verifier, policy analysis, gap analysis (`Send` fan-out), monitoring, reporting nodes; HITL gates for findings/tasks/publication; `build_graph` + Mermaid export (`make graph`, `docs/generated/graph.md`); risk rule matrix (domain), citation verification + decision-language guard (services); 27 graph tests. Added `langgraph`. ADR-011. `make check`: 224 passed | b19697c |
| 2026-12-14 | M1 (slice 3/3) | Alembic `0001` (runs, steps, approvals, append-only audit trigger), `SqlRunStore` + in-memory store, Postgres checkpointer with strict derived serde allow-list, in-process `Runner` (launch, decide, recover), SSE event bus, `/api/v1/runs` + `/api/v1/approvals`, composition root (`bootstrap.py`), demo mock script, integration tests (AT7, crash recovery, store). Dev DB on port 5433. Added `langgraph-checkpoint-postgres`, `sqlalchemy`, `alembic`, `psycopg[binary]`. ADR-012. `make check` 239 passed; `make test-integration` 4 passed (5 consecutive runs) | (this commit) |
