# Progress — shared memory between sessions

Agents: read this first and update it last (AGENTS.md §2). Record only **observed** results.
What's *built* is tracked here, and what's *understood* is tracked in [LEARNING_PATH.md](LEARNING_PATH.md).

## Current state
- **Active milestone:** [M0 — Platform foundation](milestones/M0_foundation.md)
- **Last updated:** 2026-12-14
- **Baseline:** the repo has been re-scoped to **RegComply GH** (a Regulatory Compliance Copilot). Specs, the agent design, and milestones are written. Tooling (uv, ruff, mypy strict, pytest, CI, Makefile) and the architecture fitness tests are in place, and `make check` passes. No application code yet.

## Milestone status
| ID | Name | Status | Date | Evidence |
|---|---|---|---|---|
| M0 | Platform foundation | ⬜ | | |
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
_None yet. Link committed reports in `evals/reports/`. Never paste targets as results._

## Known gaps / tech debt
- The CI `integration` job tolerates "no tests collected" until M1.

## Backlog
-

## Session log
| Date | Milestone | Summary | Commit |
|---|---|---|---|
| 2026-12-14 | — | Re-scoped starter pack to the Regulatory Compliance Copilot; agent-ready structure | |
