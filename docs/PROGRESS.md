# Progress — shared memory between sessions

Agents: read this first and update it last (AGENTS.md §2). Record only **observed** results.
What's *built* is tracked here, and what's *understood* is tracked in [LEARNING_PATH.md](LEARNING_PATH.md).

## Current state
- **Active milestone:** [M2 — Regulatory corpus ingestion](milestones/M2_corpus_ingestion.md) (slices 1–2 of 3 done; slice 3 pending: OCR and the real corpus. Real-corpus ingestion needs the owner's manifest verification below)
- **Last updated:** 2026-12-15
- **Latest:** **M1 closed (2026-12-15).** All 11 acceptance tests are automated and passing. Independent security and RAG/eval reviews found no blockers. 12 confirmed findings were fixed with regression tests, and 5 are listed under Known gaps. Final gate: `make check` 269 passed, and `make test-integration` 5 passed on Postgres, 3 consecutive runs.
- **Baseline:** the repo has been re-scoped to **RegComply GH** (a Regulatory Compliance Copilot). Specs, the agent design, and milestones are written. Tooling (uv, ruff, mypy strict, pytest, CI, Makefile) and the architecture fitness tests are in place, and `make check` passes. No application code yet.

## Milestone status
| ID | Name | Status | Date | Evidence |
|---|---|---|---|---|
| M0 | Platform foundation | ✅ | 2026-12-14 | M0-AT1…AT8 automated and passing (`make check`: 64 passed, 0 failed); `/health` checked live with uvicorn + curl |
| M1 | Agent runtime skeleton (6 agents wired) | ✅ | 2026-12-15 | AT1–AT11 automated and passing (`make check` 269 passed; `make test-integration` 5 passed incl. AT7 on Postgres). Live gap run via uvicorn + curl. Security + RAG/eval reviews: 0 blockers; confirmed findings fixed (ADR-013) |
| M2 | Regulatory corpus ingestion | 🟨 | 2026-12-15 | Slices 1–2 of 3: AT1–AT6 automated and passing on the synthetic corpus (`make check` 453 passed; `make test-integration` 8 passed); agent tools read the ingested corpus. AT7–AT8 pending (slice 3: OCR, real corpus) |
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
- **M2-AT2 (synthetic corpus only, 2026-12-15):** definitions F1 = 1.00 (12 gold), cross-references F1 = 1.00 (26 gold), recorded threshold 0.95. Gold and rules have the same author, so this shows the rules handle the forms in the fixture. It is **not** accuracy on real regulations.
_Link committed reports in `evals/reports/`. Never paste targets as results._

## Known gaps / tech debt
- `starlette.testclient` warns that `httpx` is deprecated in favour of `httpx2`. Harmless for now; revisit when upgrading test deps.
- Dev Postgres now listens on host port **5433** (5432 was taken by another local Postgres). CI still uses 5432 on its own runner. A developer `.env` created before this change must update `DATABASE_URL` to `:5433`.
- M1 slice 2: the supervisor classifies QA intent but doesn't decompose multi-part questions yet (`decompose_question` is allow-listed; used in M4).
- M1 slice 2: `review_obligations` is implemented (payload + checks, unit-tested) but wired into the graph only in M5 (ADR-011).
- M1: the citation verifier checks existence, exact substring, a minimum quote size, and that stated durations, percentages and cedi amounts appear in the quote. Whether a quote *supports* a statement in general (entailment), and the explicit in-force/version check, arrive in M4. M1 evidence and obligations come from as-of-filtered tools.
- M1 review (RAG #6): when the research tool loop's final grade is invalid, the node goes straight to human review with no retry. INV-07's retry applies to structured calls only, until the real tool-loop adapter lands (M4).
- M1 review (security #6): approving or editing a gate also accepts items flagged `needs_human_review` without individual acknowledgement. Requiring explicit acknowledgement is a review-UX change for M6/M10.
- M1 review (security #8): LLM turns *inside* a tool loop aren't charged against `max_steps` one by one. Only `max_iterations` caps them (see also the token note below). Fix with the real tool-loop adapter (M4).
- M1 review (suspected): the append-only audit trigger can be dropped by the table's owner. In deployment the app must connect as a role that doesn't own the tables (M9 hardening).
- M1 review: report runs take their source run's as-of date. Gap runs gather no provision evidence in M1, so findings carry provenance through their obligation only (`evidence_ids` empty) until M6.
- M1 slice 3: if a crash interrupts a node mid-execution, its already-recorded steps may be recorded again when the node re-runs (not at interrupts; ADR-012).
- M1 slice 3: SSE history is per process. After a restart `/events` reports only the stored status.
- M1 slice 3: `latency_ms` is 0 for fixture tools (they finish in under 0.5 ms). Real tools measure real latency.
- M1 slice 3: correlation IDs aren't yet passed from the HTTP request into tool context or audit events of background runs.
- M1 slice 1: token budgets inside one tool loop are checked when the loop returns, not per turn (ADR-010). Steps and time are checked per call.
- M1 slice 1: budgets not given in AGENTIC_DESIGN §4 (most step and time limits) are marked "(M1 default)" in `config/agents.yaml`. Tune them from measurements.
- M1 slice 1: prompt IDs in `config/agents.yaml` are pinned, but the prompt files don't exist yet. They arrive with each agent's real implementation (M4+).
- Uvicorn's own access log isn't routed through structlog/redaction. It logs only method, path and status, but should be unified (NFR-OBS) when request logging is added.

- M2 slice 1: the LLM fallback for definitions/cross-references is not built (rule-based only). Add it behind a port once LLM adapters exist (M4), if the real corpus shows the need.
- M2 slice 1: the segmenter doesn't yet handle Schedules, "ARRANGEMENT OF SECTIONS" tables of contents, or decimal clauses whose parent section line is missing. Check against the real corpus in slice 3.
- M2 slice 1: references in front matter (e.g. "Issued under section 3 of …") aren't extracted, because front matter belongs to no provision.
- M2 slice 1: other instruments are recognised only through the alias table (reference numbers and short titles); "the Act" without an alias stays unresolved by design (INV-04).
- M2 slice 2: the default corpus manifest is the synthetic one (the scripted demo and M1 placeholder data cite it). Switch `CORPUS_MANIFEST_PATH` to `data/corpus/manifest.yaml` once the owner has verified it (slice 3); the demo script then needs the synthetic instrument too or is disabled with a warning.
- M2 slice 2: citation quotes must match the canonical text exactly, and canonical text keeps the PDF's line breaks, so a quote that spans a wrapped line fails verification. Fine for the synthetic corpus (quotes are kept on one line); M4 must match quotes whitespace-insensitively (still mapping back to exact offsets) before real regulations are cited.
- M2 slice 2: obligations, diffs and source updates are still placeholder records (until M5/M7), now pointing into the ingested corpus by reference.
- M2 slice 2: `search_provisions` on the knowledge store is keyword overlap only, a placeholder until M3 hybrid retrieval. Ranks are positions, never confidence (INV-09).
- M2 slice 2: with `CHECKPOINTER=memory` the corpus lives in memory and is empty after a restart until a sync runs.
- M2 slice 2: a sync runs as an in-process background task. A crash marks the running job `failed` at the next startup; rows it already saved are complete (one transaction per version), so re-running the sync finishes the rest.
- M2 slice 2: if two manifest entries pin the same file, they are stored as two rows with the same blob (by design: rows are per manifest key).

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
| 2026-12-15 | M2 (slice 1/3) | Domain: knowledge-plane models, ingestion state machine, `resolve_in_force` (conservative: unverified, undated, unknown end and conflicting versions go to review). `DocumentParser` port, pypdf text-layer and stdlib HTML adapters. Services: canonical text (furniture removal, page map), provision segmenter (Part/section/Paragraph/decimal clause/(1)/(a)/(i), sequence checks, marginal headings), definition and cross-reference extractors with alias-based cross-instrument resolution, as-of view with partial amendments. Synthetic "Examplia" corpus (5 instruments, gold labels, reproducible PDFs). M2 spec: migration renumbered `0003`. Added `pypdf`, `reportlab` (dev). `make check` 374 passed | a09a266 |
| 2026-12-15 | M2 (slice 2/3) | Corpus manifest schema (strict, https + per-entry domain, pinned hashes, path containment) replacing the synthetic `catalog.json`; content-addressed write-once blob storage; allow-listed, rate-limited fetcher (every redirect hop checked) + `scripts/fetch_corpus.py` (never edits the manifest); `CorpusSync` (instruments, versions, append-only metadata history, cross-instrument linking, outcome report); Alembic `0003` knowledge plane (public-only check, append-only triggers, one running sync); `SqlCorpusStore` + in-memory store; `CorpusReader` port (fixtures default, knowledge store opt-in) behind the unchanged M1 tools; `/corpus/sync` (+ additive `GET /corpus/sync/{job_id}`), `/instruments`, `/instruments/{id}/versions`, `/provisions/{id}`. Fixed: metadata fingerprint now ignores JSON key order (Postgres reorders keys). Added `httpx` (runtime). ADR-014. `make check` 434 passed; `make test-integration` 8 passed; migration downgrade/upgrade checked | 0d3a717 |
| 2026-12-15 | M2 (slice 2b) | Agent tools now read the ingested corpus everywhere: the M1 "Synthetic AML Directive" became a synthetic corpus instrument (two versions, gold labels, reproducible PDFs); placeholder obligations/diffs/source updates reference corpus rows by readable `ref:` (resolved from the manifest, checked by a test); `list_obligations` decides in-force through the corpus; `FixtureCorpusReader` and `CORPUS_SOURCE` removed; startup sync when the store is empty; demo script receives the cited provision ID. Fixed: a wrapped first line was taken as a run-in heading (found by the new gold). Removed obsolete `tests/fixtures/m1/public/{provisions,definitions,cross_references}.json` (content moved into the corpus). `make check` 453 passed; `make test-integration` 8 passed | (this commit) |
| 2026-12-15 | M1 close | `/close-milestone`: independent security and RAG/eval reviews (0 blockers). Fixed: decision-language bypasses (normalisation + more patterns; body sentences and drafted tasks now guarded), fragment/contradicting citations (min quote size, quantity check, quote offsets), abstaining answers keep no claims, obligations filtered by as-of + verified, unsupported 'covered' → unclear with no invented evidence IDs, reports cite only verified evidence, report as-of inherits source run, decision lost on crash between approve and resume (Alembic `0002` stores the decision; recovery replays it), tenant filter in every write, SoD can't be disabled outside dev/test, bounded SSE history. ADR-013. `make check` 269 passed; `make test-integration` 5 passed ×3 | (this commit) |
