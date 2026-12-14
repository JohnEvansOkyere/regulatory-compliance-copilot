# Architecture decision log

Template: **Date · Status · Context · Options · Decision · Consequences · Revisit when**.

---

## ADR-000 — Modular monolith with ports & adapters
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** one engineer plus coding agents. The product needs ingestion, retrieval, agents, review, and audit, and must be easy to run and test locally.
- **Decision:** a FastAPI modular monolith with `domain / ports / services / agents / adapters / api` layers enforced by architecture tests, and PostgreSQL + pgvector.
- **Revisit when:** measured load or team ownership justifies separating ingestion or agent workers.

## ADR-001 — Tooling: uv, ruff, mypy --strict, pytest, Makefile, CI
- **Date:** 2026-12-14 · **Status:** accepted
- **Decision:** `make check` is the single definition-of-done gate, and CI runs the same targets.

## ADR-002 — Vendor-neutral providers with offline mocks
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** banks ask where data goes, contributors may lack API keys, and CI must be deterministic.
- **Decision:** every external capability sits behind a Protocol with a deterministic mock, a local adapter, and optional hosted adapters (Claude, OpenAI). There's a full local-model profile.

## ADR-003 — Postgres for everything first (FTS + pgvector + checkpoints + audit)
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** the original sketch proposed Qdrant. One datastore keeps RLS, transactions, and backups simple, and pgvector HNSW is ample at corpus scale (thousands to low millions of units).
- **Options:** Qdrant; Postgres + pgvector; Elastic/OpenSearch.
- **Decision:** Postgres. `VectorIndex` is a port, so a Qdrant adapter can be added if evals or latency show a need.
- **Revisit when:** p95 retrieval latency or recall at scale is measurably limited by pgvector, or hybrid scoring needs features FTS lacks.

## ADR-004 — LangGraph supervisor + six agents, wired end to end from M1; node modes justified by evals
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** the product has distinct responsibilities (research, policy analysis, gap analysis, monitoring, reporting) with human approval points, durable long runs, and auditability needs.
- **Options:** a single agent with many tools; hand-rolled orchestration; LangGraph multi-agent.
- **Decision:** LangGraph `StateGraph` with a supervisor and six agent nodes, a typed `CaseState`, a Postgres checkpointer, `interrupt()` for HITL, and `Send` for per-obligation fan-out. The full graph is built in M1 with stub nodes, and real implementations land milestone by milestone. Each node declares `mode: agentic | workflow | deterministic`. Changing a mode requires eval evidence (quality, cost, latency).
- **Consequences:** the architecture is visible and demo-able early, and capability grows under measurement. LangGraph stays confined to `agents/` (architecture test), so services remain framework-free.
- **Revisit when:** LangGraph limits durability or testing, or a node is shown to be better as plain code.

## ADR-005 — Obligation register as the core analytical unit
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** comparing policies to raw text chunks is noisy and unmeasurable.
- **Decision:** extract atomic, cited obligations and have humans verify them. Gap and change analysis operate on obligations and their lineage across versions.
- **Consequences:** an extra extraction and verification step, in exchange for measurable gap and change detection and a durable asset clients value.

## ADR-006 — Product focus is a Regulatory Compliance Copilot (not a loan-pack copilot or an ops copilot)
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** the goal is a project that proves senior-level RAG and agentic engineering *and* solves a problem an institution would pay for. Three options were considered.
- **Options:**
  1. *OpsMind AI*, an operations copilot for shipping and logistics firms. Dropped: weak willingness to pay in the target market.
  2. *Loan-pack copilot* (the original starter pack). Dropped: it needs real customer PII to be useful, has slow bank adoption, and most of the work is OCR and extraction rather than RAG.
  3. *Regulatory Compliance Copilot* for Ghanaian banks, fintechs, and MFIs.
- **Decision:** option 3. Three modules (Knowledge Assistant, Policy Gap Analyzer, Change Analyzer) on a reusable core.
- **Why:** the public regulatory corpus means no customer data is needed. It has recurring, high-stakes value (keeping up with regulatory change). It's naturally hard RAG (versions, amendments, multi-hop, citations) and naturally agentic (gap and impact analysis). The commercial path runs from a free public-corpus pilot to private policy analysis.
- **Consequences:** the loan-pack specs were removed (they remain in git history, commit 74ebc44). A real institution may later want document-intake features as an add-on.
- **Revisit when:** discovery interviews (PRODUCT_BRIEF §Validation plan) contradict the problem hypothesis.

## ADR-007 — Corpus sourcing and verification policy
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** an AI compliance product that cites outdated or unofficial text is worse than useless. The first corpus pass showed that news reports misstated a supersession chain (the Nov 2025 Ghana Card SGN replaces a June 2022 SGN, not the Jan 2022 notice).
- **Decision:**
  - Only **official domains** are sources (bog.gov.gh, fic.gov.gh, dataprotection.org.gh, …), enforced by `allowed_domain`. Mirrors and aggregators are never sources.
  - **GhaLII** content is CC BY-NC 4.0, so it's for development reference only and never the source of record for a commercial product.
  - Metadata comes from the **document text**, with evidence recorded. News and search results are leads only, flagged `unverified`.
  - Every manifest entry is `verified: false` until a human checks it. Unverified versions are ingested as `needs_review` and never treated as in force.
  - Dates are recorded with their real precision: `null` + the exact wording when no day is stated, and `resolve_in_force` routes these to review.
  - Originals are git-ignored, hash-pinned, and never redistributed.
- **Consequences:** a slower corpus build and some documents left pending, but a citation trail that survives an auditor's scrutiny.

## ADR-008 — OCR fallback is mandatory in M2
- **Date:** 2026-12-14 · **Status:** accepted
- **Context:** the real corpus contains an image-only scan of the core AML statute (Act 1044), and the 2026 cyber directive has image-only front pages.
- **Decision:** M2's `DocumentParser` uses the text layer first, with a Tesseract (or equivalent) fallback per page. It records `text_layer`, OCR use, and page quality, and low-quality pages go to human review. Docling stays an open decision.
- **Consequences:** a system dependency (tesseract) for full ingestion. CI uses the synthetic corpus and skips OCR tests when the binary is absent.

---

## ADR-009 — Error codes: closed list, additive-only, HTTP status authoritative
- **Date:** 2026-12-14 · **Status:** accepted (owner-approved in M0)
- **Context:** framework-raised errors (wrong HTTP method, other unmapped 4xx) had no code in `docs/API_CONTRACTS.md`. Options were to remap them onto existing codes or extend the list.
- **Options:** remap onto existing codes (e.g. 405 → `validation_error`); add `method_not_allowed` and `bad_request`; switch to RFC 9457 Problem Details.
- **Decision:** add `method_not_allowed` (405, with `Allow` header) and `bad_request` (other 4xx). The HTTP status is always authoritative. New codes may be added within `v1`; existing codes are never renamed or removed; clients treat unknown codes by status class. Keep the custom envelope rather than RFC 9457 for now.
- **Consequences:** status codes stay accurate for proxies and monitoring; clients stay forward-compatible. A test pins the 405 behaviour.
- **Revisit when:** external integrators need a standard error format (consider RFC 9457 in a `v2`).

## Open decisions (resolve in the named milestone, with evidence)
| Topic | Candidates | Milestone | Decide by |
|---|---|---|---|
| PDF/HTML parsing | pypdf/pdfplumber vs Docling (vs Unstructured) | M2 | provision-tree accuracy on the corpus, licence, install weight |
| Lexical retrieval | Postgres FTS vs ParadeDB pg_search (BM25) | M3 | recall@k ablation |
| Embeddings | bge/e5 local vs hosted | M3 | recall@k, latency, cost, residency |
| Reranker | none vs bge-reranker vs hosted | M3 | nDCG gain vs latency |
| Default hosted LLM | Claude vs OpenAI (both as adapters) | M4 | eval quality, cost, structured-output reliability |
| Report export | Markdown → DOCX/PDF library | M8 | fidelity, deps |
| UI | Next.js vs HTMX | M10 | time vs signal |
