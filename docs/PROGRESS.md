# Progress — shared memory between sessions

Agents: read this first and update it last (AGENTS.md §2). Record only **observed** results.
What's *built* is tracked here, and what's *understood* is tracked in [LEARNING_PATH.md](LEARNING_PATH.md).

## Current state
- **Active milestone:** [M1 — Agent runtime skeleton](milestones/M1_agent_runtime.md)
- **Last updated:** 2026-12-14
- **Latest:** M0 closed 2026-12-14. `make check` passes (64 tests). M1 is next.
- **Baseline:** the repo has been re-scoped to **RegComply GH** (a Regulatory Compliance Copilot). Specs, the agent design, and milestones are written. Tooling (uv, ruff, mypy strict, pytest, CI, Makefile) and the architecture fitness tests are in place, and `make check` passes. No application code yet.

## Milestone status
| ID | Name | Status | Date | Evidence |
|---|---|---|---|---|
| M0 | Platform foundation | ✅ | 2026-12-14 | M0-AT1…AT8 automated and passing (`make check`: 64 passed, 0 failed); `/health` checked live with uvicorn + curl |
| M1 | Agent runtime skeleton (6 agents wired) | ⬜ | | |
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
- The CI `integration` job tolerates "no tests collected" until M1.
- `starlette.testclient` warns that `httpx` is deprecated in favour of `httpx2`. Harmless for now; revisit when upgrading test deps.
- Uvicorn's own access log isn't routed through structlog/redaction. It logs only method, path and status, but should be unified (NFR-OBS) when request logging is added.

## Backlog
- Makefile `eval` target message says the harness arrives in M5; AGENTS.md says M3. `evals/__main__.py` placeholder now prints M3. Align the Makefile text.

## Session log
| Date | Milestone | Summary | Commit |
|---|---|---|---|
| 2026-12-14 | — | Re-scoped starter pack to the Regulatory Compliance Copilot; agent-ready structure | |
| 2026-12-14 | M0 | Settings, redacting logs, correlation IDs, error envelope, Principal/roles/dev tokens, Clock/Ids, health endpoints, layer packages. `make check` green; `/health` verified live. Contract: added `bad_request`/`method_not_allowed` and the unknown-code rule (ADR-009, owner-approved) | (uncommitted) |
