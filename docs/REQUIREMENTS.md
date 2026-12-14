# Requirements

IDs are referenced by milestone specs and acceptance tests.

## Functional requirements

### FR-01 Regulatory corpus ingestion
- Ingest instruments (acts, directives, notices, guidelines, circulars) from PDF/HTML via a **corpus manifest**: source URL, issuer, instrument type, title, reference number, version, status (`draft | in_force | superseded | revoked`), `effective_from`/`effective_to`, `supersedes`/`amends` links, jurisdiction, retrieval date, SHA-256, and reuse terms.
- Parse into a **provision tree** (Part > Section > Subsection > Paragraph > Item), preserving numbering, headings, page numbers, and character offsets. Never silently drop text. Unparseable spans are flagged.
- Extract **defined terms** ("In this Directive, 'customer' means…") and **cross-references** ("subject to section 12(3)") as graph edges.
- Ingestion is idempotent by content hash. A new version creates a new `InstrumentVersion` and never overwrites the old one.

### FR-02 Internal policy ingestion (tenant-private)
- Upload internal policies (PDF/DOCX/MD) into a tenant, parsed into the same provision-tree structure.
- Policies carry owner, department, version, approval date, and review date.

### FR-03 Hybrid, time-aware retrieval
- Lexical (BM25/FTS) + dense retrieval, fusion, reranking, and parent/ancestor context expansion.
- Mandatory in-query filters: tenant/visibility, instrument status, and `as_of` effective-date resolution.
- Each retrieval returns provisions with full provenance and a per-stage trace.

### FR-04 Regulatory Knowledge Assistant (Module A)
- Answers with claims labelled `regulatory_text | interpretation`. Each claim cites provisions, and quotes are verified.
- Statuses: `answered | abstained | clarify | conflict`, plus applicability (as-of date, instruments considered), limitations, and human follow-up.
- Supports multi-part and multi-hop questions (definitions, cross-references, regulation vs internal policy).
- Multi-turn: follow-up questions resolve against conversation context, and citations stay scoped per turn.

### FR-05 Obligation register
- Extract atomic obligations from in-force provisions: actor, modality (`shall | shall_not | may | should`), action, object, conditions, deadlines/thresholds, and source provision span.
- Each obligation's status is `suggested → verified | rejected`, verified by a human with a reason. Only verified obligations feed the formal gap reports (suggested obligations can be included, flagged as such).
- Obligations are versioned with their instrument version and keep lineage across versions (same obligation, changed, or new).

### FR-06 Policy Gap Analyzer (Module B)
- Input: an internal policy plus a scope (instruments, topics, or obligation tags), resolved as of a date.
- Output per obligation: coverage `covered | partial | missing | unclear`, matched policy spans, rationale, suggested risk (`high | medium | low`) with its basis, suggested action, and review status.
- The report shows coverage statistics, the top gaps, and a full evidence appendix. It's exportable (Markdown/DOCX/PDF) only after human approval.

### FR-07 Regulatory Change Analyzer (Module C)
- Compare two instrument versions, or a new instrument against the register. Provision-level diff (added / removed / modified / moved / renumbered), then obligation-level changes (new / removed / tightened / relaxed / clarified).
- Impact: affected internal policy sections per tenant, plus a list of affected departments (from policy metadata).
- Draft remediation tasks (title, linked obligation, affected policy, suggested owner and department, suggested due date from the effective date). Tasks are created only after human approval.
- Monitoring: a scheduled job checks configured sources for new documents and queues a change analysis (fetching is opt-in and rate-limited).

### FR-08 Reporting
- Generate reports for Modules B and C from verified data only. Every statement traces to a finding or citation.
- Reports are versioned, and approval and publication are human actions recorded in the audit trail.

### FR-09 Agent runtime
- A supervisor plus six agents (see `docs/AGENTIC_DESIGN.md`) on a LangGraph state graph, with persistent checkpoints, human-in-the-loop interrupts, resumable runs, allow-listed tools, and per-run budgets.
- Every run is traceable through `GET /api/v1/runs/{id}` (steps, tools, tokens, cost, timings, outcome).

### FR-10 Audit, access, and observability
- Roles: `viewer`, `analyst`, `compliance_officer`, `admin`. Each approval action requires `compliance_officer`+.
- An append-only audit trail covering ingestion, retrieval traces, agent steps, approvals, edits, and exports.
- Correlation and run IDs, structured redacted logs, and OpenTelemetry traces.

## Non-functional requirements
- **NFR-REL** Idempotent ingestion and resumable graph runs. No lost work on restart.
- **NFR-SEC** Tenant isolation in queries *and* in the database (Postgres RLS), least-privilege tools, and server-side authorisation.
- **NFR-PRIV** No customer PII in scope. Tenant policies are treated as confidential (no logging of text, opt-in hosted LLMs).
- **NFR-EXP** Every output traces to source spans. Agent decisions are explainable through traces and decision summaries, not chain-of-thought.
- **NFR-PERF** Targets to measure (not claims): Knowledge Assistant p95 < 8s with a hosted LLM; gap analysis of a 30-page policy < 5 min.
- **NFR-COST** Per-run token and cost ledger, with budgets enforced per agent and per run.
- **NFR-PORT** A full local-model profile (Ollama/vLLM + local embeddings + local reranker).
- **NFR-MNT** Modular monolith, typed interfaces, architecture fitness tests, ADRs.

## Domain notes (Ghana)
- Primary issuers in scope include the Bank of Ghana (acts administered, directives, notices, guidelines), the Financial Intelligence Centre (AML/CFT guidance), and the Data Protection Commission.
  - Example instruments: the Banks and Specialised Deposit-Taking Institutions Act, 2016 (Act 930); the Anti-Money Laundering Act, 2020 (Act 1044); the Data Protection Act, 2012 (Act 843); the Payment Systems and Services Act, 2019 (Act 987); and the BoG Cyber & Information Security Directive.
  - **Verify every title, number, date, and URL from the official source when building the manifest. Never take them from this file or from an LLM.**
- Regulations are frequently amended by later notices. Supersession and amendment links are first-class data.
- Numbering styles vary (`s. 12(3)(b)`, `Section 4.2.1`, `Paragraph 7`). The provision-path normaliser must handle all of them.

## Data rules (INV-02)
- Public regulatory documents are referenced in `data/corpus/manifest.yaml`. Downloaded files are git-ignored and re-fetched by script, with hashes verified.
- Internal policies are **synthetic**: fictional institutions ("Akoma Microfinance Ltd (fictional)"), clearly watermarked, with **deliberately planted gaps** whose ground truth is recorded for evals.
- CI uses `tests/fixtures/synthetic_regulator/`, a small fictional regulator corpus with two versions, amendments, definitions, and cross-references, so tests are offline and deterministic.
