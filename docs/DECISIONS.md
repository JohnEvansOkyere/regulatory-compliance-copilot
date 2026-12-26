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

## ADR-010 — Tool calls: runtime-owned execution, injected scope, refusal instead of exceptions
- **Date:** 2026-12-14 · **Status:** accepted (M1 slice 1)
- **Context:** INV-10/11/13 require that a model can never run a tool outside its allow-list, change state, or choose the tenant. Vendor tool-calling APIs differ, and LLM adapters must stay replaceable (INV-16).
- **Decision:**
  - `LLMProvider.tool_loop(request, execute)` lets the adapter drive the vendor's message format, but **every** tool call goes through the `execute` callback the agent runtime supplies. That callback checks the budget, then calls `ToolRegistry.invoke`, which checks the agent, allow-list, `read_only`, `min_role` and scope.
  - `ToolContext` (tenant, principal, as-of, run) is injected by the registry. Tool argument models forbid extra fields, and the `@tool` decorator refuses any schema containing a scope field. A call whose arguments *try* to set one is refused and audited as `scope_override_attempt`, not silently ignored.
  - Refusals, invalid arguments and tool errors come back as typed outcomes (codes only, recorded as steps). Refusals are also audited. They never raise, so a node can continue or escalate. Budget exhaustion halts the loop.
  - The provider returns raw JSON. Validation, the one retry and `needs_human_review` live in one runtime helper (`agents/structured.py`), never in adapters (INV-07).
  - `Role`/`Principal` moved from `core.security` to `domain.access` (re-exported), so `agents/` and `services/` can use them without importing FastAPI.
- **Consequences:** one enforcement point that's easy to test. Token budgets inside a single tool loop are checked when the loop returns, not per turn (steps and time are checked per call).
- **Revisit when:** a real provider needs per-turn token accounting (M4), or streaming tool calls.

## ADR-011 — How the M1 graph realises AGENTIC_DESIGN §2 (gap ordering, HITL gates, IDs)
- **Date:** 2026-12-14 · **Status:** accepted (M1 slice 2)
- **Context:** §2's diagram routes `gap_analysis` as SUP → Policy Analysis → Gap Analysis, with a dotted "obligations in scope" edge from Research. But Policy Analysis needs the in-scope obligations before it can retrieve candidate policy spans for each one. LangGraph also discards a node's updates when it calls `interrupt()`, and re-runs the node from its start on resume.
- **Decision:**
  - **Gap ordering.** The supervisor's plan for `gap_analysis` has two segments: [research (scope obligations, one deterministic `list_obligations` call) → citation_verifier] → supervisor → [policy_analysis → gap_analysis ×N (`Send`) → review_findings]. This uses only edges that exist in §2 and makes the dotted edge concrete. No agent, mode or `CaseState` field is added.
  - **Plan segments.** `PlanStep` gains `segment`, and its `node` may name a HITL gate. The supervisor starts a segment and marks it done (or escalated) when control returns.
  - **HITL gates take two passes.** The first pass sets `status="awaiting_human"`, so the paused checkpoint and `GET /runs` say so. The second pass calls `interrupt()`. Nothing before `interrupt()` has side effects. `check_resume` (tenant, role ≥ compliance_officer, SoD, reason for reject/edit, editable fields, re-validated values) runs in the API before resuming (slice 3, which also audits refusals) and again in the gate. An invalid decision re-interrupts and never takes effect.
  - **`review_obligations`.** Its payload and checks exist now. It's wired into the graph with obligation extraction in M5, because none of the four M1 task types triggers it.
  - **Report runs** are seeded by the launcher with the source run's state. The reporting node uses only approved items.
  - **Deterministic IDs.** Nodes derive IDs from their inputs (`finding-<obligation_id>`, `report-<run_id>`, `<interrupt>:<run_id>`), so replay and resume are deterministic.
  - **The research iteration cap** (6, §4) counts as the agent's budget: hitting it escalates like any other budget.
- **Consequences:** the graph shape is stable for M4–M8. Gap runs pass through the supervisor once more (3 routing steps of 10).
- **Revisit when:** obligation scoping needs an LLM (then Research runs agentically for gap runs too), or a second gap-style workflow appears.

## ADR-012 — M1 runtime persistence: one switch, strict checkpoints, in-process runner
- **Date:** 2026-12-14 · **Status:** accepted (M1 slice 3)
- **Context:** M1 needs durable runs (AT7), run traces (AT8) and a run/approval API without new infrastructure (AGENTS.md §7).
- **Decision:**
  - **One switch.** `CHECKPOINTER=memory|postgres` selects both the LangGraph checkpointer and the run store (runs, steps, approvals, audit), so a deployment can't end up half-durable. Alembic `0001` owns our tables. The LangGraph saver's `setup()` owns its checkpoint tables.
  - **Strict checkpoint deserialization.** The serializer's allow-list is *derived* from `CaseState` and the `Send` payload (every model and enum they reach). Anything else in a checkpoint is refused. This removes LangGraph's "unregistered type" warning, which a future LangGraph turns into a hard failure.
  - **`durability="sync"`.** Each checkpoint is written before the next step, so a crash loses no completed step. At startup the runner resumes runs left `running`, and paused runs keep waiting.
  - **In-process runner** (asyncio tasks, no queue). Events for SSE are kept in memory per process. After a restart, `/events` reports the stored status. A queue is added only if M9 measurements justify it.
  - **API rules.** `POST /api/v1/runs` is dev/test-only (404 elsewhere), requires `Idempotency-Key` (400 if missing; replay returns the same run with `Idempotent-Replayed: true`; reuse with a different body is 409 `idempotency_conflict`). `POST /approvals/{id}`: role below compliance_officer, or a refusal for tenant or SoD reasons, is 403. A missing reason or invalid edit is 422. An already-decided approval is 409. Every refusal is audited (`approval.refused`).
  - **Integration tests** create, migrate and drop their own database per session. In CI an unreachable database fails instead of skipping.
- **Consequences:** durable, inspectable runs on the existing Postgres. Steps of a node interrupted mid-execution by a crash may be recorded twice when the node re-runs. That doesn't happen at interrupts (AT7), and dedup is revisited with M9 hardening.
- **Revisit when:** runs must survive a process holding SSE subscribers (then use Postgres LISTEN/NOTIFY), or run volume needs a worker queue (M9).

## ADR-013 — M1 close-out: review findings and the rules they set
- **Date:** 2026-12-15 · **Status:** accepted (M1 close)
- **Context:** independent security and RAG/eval reviews of the whole M1 diff found no blockers, but several should-fix issues.
- **Decision:**
  - **Approvals survive a crash.** The full decision (approver, reason, edits) is stored on the approval row (Alembic `0002`, `resume_payload`, never returned by the API). At startup, a run paused at a gate whose approval is decided is resumed *with that decision*. The gate re-checks it, and that's where `approval.decided` is audited. A run that never reached a checkpoint is marked `failed`.
  - **Writes are tenant-filtered too.** `update_run` and `decide_approval` include `tenant_id` in the query, not only reads (INV-13 defence in depth).
  - **Decision-language guard.** Text is normalised before matching (NFKC, Unicode dashes, whitespace). Paraphrases are covered: meets/satisfies requirements, conforms to, in breach/violation of, no compliance gaps. It now checks *every* report sentence and model-drafted task text, not only the executive summary. It stays a deterministic floor; M8 adds the adversarial eval gate.
  - **Citation rule.** A quote must be at least 3 words and 12 characters, and an exact substring. Every duration, percentage or cedi amount in the statement must appear in the claim's surviving quotes. Surviving citations record `quote_start/quote_end`. An answer that abstains keeps no claims.
  - **Gap findings.** A `covered`/`partial` assessment with no real policy segment becomes `unclear` and is flagged. Findings don't claim evidence IDs that don't exist. `list_obligations` returns only `verified` obligations whose provision is in force on the run's as-of date.
  - **Reports.** Report runs are judged as of their source run's date. A different `as_of` is refused (422). Executive-summary sentences may cite only `verified` evidence.
  - **Segregation of duties** can be disabled only in development/test (settings validation, like dev tokens).
- **Deferred (Known gaps in PROGRESS):** retry for invalid tool-loop output and per-iteration step charging (with the real tool-loop adapter, M4); explicit acknowledgement of flagged items on bulk approval (M6/M10); a non-owner database role for the app (M9); entailment beyond quantities (M4).
- **Consequences:** fewer false "verified" claims and verdicts, at the cost of some legitimate short quotes being rejected (an answer then abstains). Thresholds are to be tuned against the M3/M4 eval sets.

## ADR-014 — M2 knowledge plane: version identity, metadata history, corpus reader
- **Date:** 2026-12-15 · **Status:** accepted (M2 slice 2)
- **Context:** M2 must store regulatory versions immutably (INV-14), re-sync idempotently (M2-AT5), let the owner correct manifest metadata (e.g. flip `verified`) without re-ingesting, and give the M1 tools real data without breaking the M1 graph tests, which use fixture provision IDs.
- **Decision:**
  - **A version row is one file read by one pipeline.** Its ID is `uuid5("version", manifest key, sha256, PIPELINE_VERSION)`. The same file is found again on re-sync. A changed file, or a new parser/segmenter (`PIPELINE_VERSION` bump, e.g. adding OCR), creates a new row and keeps the old one. The newest row per manifest key is current. A listed version with no file yet is registered as a metadata-only row, so `resolve_in_force` still sees it (e.g. a revoked circular).
  - **Metadata is a history, not a column.** Manifest metadata (status, dates, `verified`, relations) is appended to `version_metadata`; the newest entry is current. A changed manifest entry appends a row (`metadata_updated`); content is not re-parsed. Ingestion states are appended to `ingestion_events` the same way.
  - **The database enforces it.** Alembic `0003` triggers reject UPDATE, DELETE and TRUNCATE on every knowledge-plane table except `corpus_sync_jobs` (whose status changes). Every row carries `visibility='public'`, `tenant_id IS NULL` (check constraint): the corpus is shared read-only data (INV-13). A partial unique index allows only one running sync job.
  - **The fetcher never edits the manifest.** It downloads only from the allow-list in `config/corpus.yaml` (checked at every redirect hop, https only), refuses hash mismatches, and prints the hash of an unpinned download for the owner to verify and pin (ADR-007, INV-04).
  - **Tools read the ingested corpus.** The corpus tools read through a `CorpusReader` port backed by the store, with in-force filtering by `resolve_in_force` (INV-06); `list_obligations` asks the same reader whether an obligation's provision is in force. Tool names, arguments and result schemas are unchanged. The M1 regulation (Synthetic AML Directive) is now a synthetic corpus instrument; placeholder data for later milestones (obligations M5, diffs and source updates M7) names corpus rows by readable reference (`ref:provision:syn-aml@2026:Part II > s.13`), resolved from the manifest (key, sha256, pipeline version) to the IDs the sync produces, and a test checks every reference exists. Until the real manifest is verified (slice 3), the default manifest is the synthetic one, synced at startup when the store is empty (`CORPUS_SYNC_ON_STARTUP`).
  - **Additive endpoint.** `GET /api/v1/corpus/sync/{job_id}` lets a client follow the 202 from `POST /corpus/sync` (a sync isn't an agent run). Instrument `status` filters on the status the source states; `as_of` adds a conservative in-force state (`in_force | needs_review | not_in_force`).
- **Consequences:** history is complete and reproducible, at the cost of storage growing with each pipeline version. Reads compute "current" from history (fine at corpus scale; add a view or materialised current pointer if it gets slow).

## ADR-015 — M2 slice 3: OCR fallback identity and real-corpus segmentation rules
- **Date:** 2026-12-15 · **Status:** accepted (M2 slice 3)
- **Context:** the real corpus (10 official PDFs) showed that (a) Act 1044 is image-only and needs OCR (ADR-008); (b) a version row ID of (key, sha256, pipeline) would freeze a scan ingested before Tesseract was installed as an empty row forever, because the file never changes; (c) the slice-1 segmenter, built on the synthetic corpus, found almost no structure in real documents. Contents tables consumed the section sequence, running headers sat between provisions, and BoG guidelines and directives number differently from Acts.
- **Decision:**
  - **OCR is a per-page fallback behind the parser port.** `LayeredPdfParser` reads the text layer and sends only pages with no usable text (quality 0.0) to an `OcrEngine` (port). The adapter, `TesseractOcr`, runs the local `tesseract` binary (no network) on a 300 dpi greyscale render (`pypdfium2`, new runtime dependency). Each page records `source` (`text_layer`/`ocr`) and `quality` (Tesseract's mean word confidence, not an accuracy). Pages below `LOW_QUALITY_PAGE` (0.5, one constant now) are listed for review. If the engine is missing or fails on a page, the page stays empty with quality 0.0. Nothing is guessed (INV-04). Parsing runs off the event loop.
  - **The OCR engine is part of a version's identity only when it supplied a page.** Row ID = `uuid5(version, key, sha256, PIPELINE_VERSION)` as before, plus `("ocr", "<engine> <version>")` when any page came from OCR. A row read without OCR is reused unless it has low-quality pages and an engine is now available. Then the file is re-read into a new row and the old row is kept (INV-14). The same engine re-syncs as a no-op; another engine version makes another row. Text-layer documents keep their IDs whether or not Tesseract is installed.
  - **Segmentation rules from the real corpus** (pipeline `m2.2`): running headers/footers are lines repeated at the top or bottom edge of at least 30% of pages (min 3). They're only peeled off page edges and compared ignoring case only, never digits. Roman and `Page | v` page numbers are also removed. Contents tables (an "ARRANGEMENT OF SECTIONS"/"TABLE OF CONTENTS" heading up to where its first marker reappears in the body, or a run of three or more page-numbered entries; for an Act arrangement whose first entry OCR lost, up to the body's first section if that is in the first third of the document) are never markers and stay in flagged front matter. Decimal sections (`1.0 HEADING`, `2.0.X`) map to `s.N`. Dotted or right-parenthesised list markers (`a.`, `iv.`, `2)`) take the levels of `(a)`, `(iv)`, `(2)`, with paths normalised to the parenthesised form and labels kept as written. Under a decimal or ALL-CAPS heading section, lists restart, so `1.` is a list item. Once a document (or schedule) has two ALL-CAPS heading sections, a `k.` line without such a heading is never a section (PDF text order can put a Part heading inside a list). Schedules/Annexures/Appendices are a new top-level `schedule` provision kind (additive enum value in the `GET /provisions` response) that restarts part and section numbering.
  - **Real-corpus checks are a separate suite.** `make test-realcorpus` (marker `realcorpus`) runs AT7/AT8 against the git-ignored originals and skips with a reason when they, or Tesseract, are absent. `make check` stays offline (INV-16). `scripts/corpus_report.py` writes `evals/reports/m2_real_corpus.md`, with counts only.
- **Consequences:** a system dependency (tesseract) for full ingestion, as ADR-008 expected. The segmentation rules are heuristics checked on 10 documents and covered by synthetic rule tests. Real-tree accuracy isn't measured until there are gold labels for a real sample. Guidelines built from unnumbered capitalised headings (BoG/FIC AML/CFT 2018, forex 2025) are only partly structured: their numbered parts are found, the rest is attached to the nearest provision.

## ADR-016 — M2 close-out: the current row is the one a sync resolved last; amendments cover their subtree
- **Date:** 2026-12-15 · **Status:** accepted (M2 close)
- **Context:** the independent M2 reviews (security and RAG/eval) each reproduced two blockers. (1) `current_versions` picked the newest *created* row per manifest key. Re-pinning an earlier file, or a sync on a host without OCR after an OCR re-read, put the manifest's metadata (including a revocation) on a row nothing reads, while the wrong row stayed current. (2) Amendments were matched by exact path only. The parent of an amended paragraph served its full text, still containing the superseded wording (`s.6` returned 6.2's "five years" after the Notice made it ten). Children of an amended provision weren't overlaid. Definitions, cross-references and ancestors skipped the amendment and uncertainty rules entirely.
- **Decision:**
  - **"Current" means "resolved last by a sync".** `VersionRecord.metadata_seq` is the store-wide order of a row's newest metadata entry (`version_metadata.seq` on Postgres; a counter in memory). No migration was needed. `current_versions` takes the highest per key. Whenever a sync resolves a manifest entry to a stored row that isn't current, it re-records that row's metadata, so it becomes current, with the new outcome `reactivated`. Metadata always goes to the row that will be read. A host without OCR reuses any stored reading of the same file by the current pipeline (preferring the one resolved last), so it never falls back to a worse reading.
  - **An amendment covers its subtree, decided by character spans** (`in_force_view.amendment_effect`, shared by the tools' reader and the AT4 view). The target is replaced by the amending text. A provision inside a replaced or uncertain target is not citable. A provision that contains one is served with its own words only (`char_start..char_end`), never its full text. An uncertain amendment without scope blocks the whole version (as before). Definitions are served only from provisions that apply unchanged and in full. Cross-references of an amended provision are the amending text's. Ancestors and cross-references of a non-citable provision are empty.
  - **One bad document fails only its own item.** A corrupt stored blob falls back to the local file, or is reported `missing_file`. Any parser or structuring exception is `parse_failed` with the exception type only. Job-level failures log the type without a traceback, and manifest errors return the class name, not server paths. OCR rendering is capped (40 MP per page by lowering the scale, 400 pages per document), and `tesseract` gets a minimal environment, not the app's secrets. A startup sync that finds another worker's sync running logs and continues.
- **Consequences:** a parent section of an amended provision reads shorter (own words only) until M4 can compose effective text with per-segment provenance. A whole version under an unscoped uncertain amendment remains uncitable. Remaining review findings are listed under Known gaps in PROGRESS.

## ADR-017 — M3 slice 1: unreadable versions, retrieval units, scope inside the search, reference lookup
- **Date:** 2026-12-15 · **Status:** accepted (M3 slice 1)
- **Context:** M3 needs time-aware retrieval whose results agree exactly with what the agent tools may cite. The M2 review left one blocker-adjacent gap (RAG S1): `resolve_in_force` ignored ingestion state and OCR quality, so a verified, dated version stored with no provisions, or with misread OCR pages, counted as in force.
- **Decision:**
  - **Unreadable versions go to review (new `ReviewReason.UNREADABLE`).** A row whose ingestion state isn't parsed-or-later, that has no provisions, or that has no file is never in force (`corpus.ingestion_issue`). It still *ends* the versions it supersedes or revokes: the old text stopped applying whether or not we can read the new one. An amendment from an unreadable version is uncertain. `resolve_records(records, as_of)` is now the one entry point used by the reader, the `/instruments?as_of=` endpoint, the ingestion report and retrieval.
  - **Provisions on low-quality OCR pages are not citable** (`provision_on_low_quality_page`), in the reader and in retrieval scope. This is per provision, not per version, so one blank cover page doesn't block a whole directive.
  - **Retrieval units are provisions' own text.** One unit per provision whose own text says more than its marker and heading; children are separate provisions, so units never cross provisions. Split at word boundaries above 256 words. `provision_header` adds a contextual header (instrument title, version, ancestor labels/headings) to the indexed text only. `fixed` (128-word windows, 32 overlap) is the structure-blind baseline; a window names every provision it overlaps and is out of scope if any of them is. Budgets count whitespace words, not model tokens.
  - **Scope is computed once per search and applied inside every index query** (`SearchScope`: strategy, tenant, in-force version IDs, excluded provision IDs). Excluded = replaced or not-citable under `amendment_effect` + low-quality pages, the same rules as `corpus_reader.effective_provision`. A search limited to some instruments also keeps the in-force versions that amend them, since the amended words live there.
  - **Direct reference lookup never guesses the instrument.** Targets come from the ingestion cross-reference grammar (`crossrefs.reference_targets`) plus abbreviations ("s.", "para", "reg."). The instrument is identified by an alias (reference number or short title) or by "the Act"/"this Directive" when exactly one in-scope instrument has that type. Identified → its matches go first; not identified → they are one more RRF list (boosted, not forced).
  - **Context items pass the same as-of check as hits**: definitions only from clauses that apply unchanged and in full; cross-reference targets re-checked on the as-of date (closes M2 review RAG S3 for the retrieval path; the `follow_cross_reference` tool still reports ingest-time resolution).
  - **Offline implementations:** `InMemoryRetrievalIndex` (Okapi BM25 k1=1.2 b=0.75, exact cosine, stats per strategy over all stored units), `HashEmbeddings` (feature hashing; no meaning, pipeline testing only), `OverlapReranker`. Multi-query and HyDE are deferred to M4 (they need an LLM); M3 measures glossary expansion only (`config/glossary.yaml`, reviewed, bidirectional).
  - **Traces hold the query's SHA-256 and length, never its text** (INV-15); evidence carries ranks, never scores (INV-09).
- **Consequences:** M2 behaviour change: a version with zero provisions, or a manifest entry with no file, is now `needs_review` instead of `in_force` in `/instruments?as_of=` and the corpus report. The in-memory BM25 has no stemming ("kept" ≠ "keep"); Postgres FTS (slice 2) will stem, so the two lexical backends will rank differently and reports must name the backend. A split piece of a long provision cites its provision's first page.

## ADR-018 — Dev-only answer-and-context endpoint for the testing screen
- **Date:** 2026-12-15 · **Status:** accepted (owner-requested, outside the active milestone)
- **Context:** The owner wants to check Q&A answers against the regulation passages behind them in the testing screen (`ui/`). `GET /runs/{id}` deliberately returns IDs and counts only, so the screen can't show either. The product endpoint (`/conversations/{id}/ask`, answer contract in RAG_DESIGN §4) isn't built yet.
- **Decision:** add `GET /api/v1/runs/{id}/answer`, **dev/test only** (404 elsewhere, like the generic launcher), viewer+, tenant-scoped (another tenant's run is 404). Q&A runs only (409 otherwise). Returns the question, the drafted claims with their citations, and every evidence item with provenance (instrument, version, provision path, page, offsets) and verification status. Evidence is public regulatory text (INV-02); tenant policy text is never evidence, and nothing is logged (INV-15). `GET /runs/{id}` is unchanged. The testing screen's 💬 Ask tab shows the chat beside the passages, with cited quotes highlighted.
- **Consequences:** a dev-only exception to "runs return no document text or model output". It goes away, or is replaced, when the conversations endpoint lands (M4). Until the real retriever and model are wired into the research agent, answers come from the scripted mock, so the screen shows the same demo answer for every question.

## ADR-019 — M3 slice 2: Postgres retrieval index, local models, tenant scope, search API
- **Date:** 2026-12-15 · **Status:** accepted (M3 slice 2; dependencies and model choice approved by the owner)
- **Context:** the pipeline from ADR-017 needed a real index, real embedding and reranking models that run without credentials, a tenant-safe scope for the policy units M6 will add, and its two consumers (the `search_provisions` tool and `POST /api/v1/search`).
- **Decision:**
  - **Alembic `0004`:** `retrieval_units` (public and tenant units in one table; a check constraint ties `visibility` to `tenant_id`; generated `tsv` with the 'english' configuration, GIN index), `retrieval_unit_vectors` (`vector(384)`, one row per unit and model, HNSW cosine index), `retrieval_traces` (JSONB, tenant-scoped reads). All three are append-only (same trigger as the knowledge plane). Dimension 384 fits bge-small-en-v1.5 and the hash mock (its default changed from 256 to 384). Another dimension needs a new migration.
  - **One scope predicate for every query** (`scope_predicate`): strategy, no excluded provision, and *either* a public unit with `tenant_id IS NULL` of an in-force version *or* a tenant unit with `tenant_id = caller` of an allowed policy version (`SearchScope.tenant_version_ids`, empty until M6). The tenant check is ANDed even when a version ID is listed. It sits in the WHERE clause before ORDER BY/LIMIT (AT3 checks the compiled SQL). Vector search sets `hnsw.iterative_scan = strict_order` (pgvector ≥ 0.8; the image has 1.0.0) and `ef_search = 100`, so a selective filter still fills `k`.
  - **Keyword search builds the tsquery from plain `[a-z0-9]+` terms joined with `|`**, so user text can never carry tsquery operators; ranked by `ts_rank_cd`.
  - **Local models through sentence-transformers** in an optional `embeddings` dependency group (`make setup-embeddings`): `BAAI/bge-small-en-v1.5` (query instruction applied to queries only, normalised vectors) and `cross-encoder/ms-marco-MiniLM-L-6-v2`. Downloaded once from Hugging Face, then offline; inference in a worker thread; `model_id` records the model and library version. **PyTorch comes from the CPU-only index** (`tool.uv.sources`): it avoids several GB of GPU libraries. Defaults stay `EMBEDDING_PROVIDER=mock`, `RERANKER_PROVIDER=none`, so CI and `make check` stay offline (INV-16). Added runtime dependency `pgvector` (SQLAlchemy type).
  - **Indexing runs after each successful sync** (`CorpusSyncService(after_sync=…)`) and at startup when a stored corpus exists, so embedding happens once, not on a user's first search. A failed indexing run is logged and never changes the sync job's result; searches still index lazily.
  - **Consumers:** `search_provisions` runs the pipeline when `ToolDeps.retrieval` is set (as-of and tenant from the run context) and returns the additive `retrieval_trace_id`. `POST /api/v1/search` follows the contract above. Both use `RetrievalService.default_config()`: hybrid when an embeddings model is configured, reranked when a reranker is. Every search's trace is persisted (INV-12); traces never hold query text (INV-15; confirmed on the live log).
- **Consequences:** the published M3 report needs `make setup-embeddings` (about 1 GB in `.venv` with CPU torch) and a one-time model download. Hash and local vectors coexist (keyed by model), so switching models re-embeds without deleting anything. There is no API to read a trace yet (backlog).

## ADR-020 — M3 slice 3: retrieval evaluation harness, reg_qa.v1, gates
- **Date:** 2026-12-16 · **Status:** accepted (M3 slice 3; plan defaults approved by the owner; dataset spot-check by the owner pending)
- **Context:** M3 must measure retrieval before generation exists (M4), with a dataset, an ablation report, hard gates and a regression gate against a committed baseline (M3-AT5…AT7).
- **Decision:**
  - **Chunking-independent relevance:** gold references are `INSTRUMENT@version#path`; a unit is relevant when it covers that provision or a descendant (a heading alone doesn't count; `s.2` never matches `s.29`). Each gold counts once; nDCG uses binary gain; questions without gold have no retrieval metrics and are left out of averages (abstention is scored from M4). All conventions are unit-tested (AT5).
  - **`reg_qa.v1`:** 76 questions (dev 39, test 37): 31 synthetic (every as-of case: amendment day, superseded, draft, not-yet-effective) and 45 real (Ghanaian phrasing where the corpus covers it; "susu" isn't in the corpus, so it appears only as a no-answer question). Written by the project author from source text before any tuning: same-author labels, stated in every report. Same-question date pairs share a split; a test enforces no question text in both splits.
  - **Real-corpus evaluation assumption:** the real manifest is unverified (ADR-007), so the app treats none of it as in force. The harness builds an in-memory manifest copy where entries count as verified and non-draft versions without a commencement day as in force from 1900-01-01; stated statuses and relations still apply (Act 749, the 2018 CISD and the June 2022 SGN stay excluded; the 2018 AML/CFT guideline stays in review). The file is never edited; every report states the assumption; no real-corpus number says which text is law.
  - **Two profiles, two baselines:** `mock` (hash embeddings, overlap reranker, in memory; `make eval`, CI) and `local` (bge-small + MiniLM cross-encoder on a temporary Postgres database; `make eval-local`, the published report). Each has its own baseline in `evals/baselines/`.
  - **Gates (exit code):** hard: out-of-force items = 0, checked independently through `KnowledgeCorpusReader` on the question's date for every hit and context item in every configuration (fixed windows: every provision touched), and cross-tenant items = 0 (0 by construction until M6, still checked). Regression: no recall@5, MRR or nDCG@10 drop over 0.03 against the profile's baseline, per corpus, split and configuration; a changed dataset is "not comparable" and fails until a new baseline is committed with it. `--update-baseline` refuses to write when a hard gate fails. A test proves the out-of-force gate catches a search run on the wrong date.
  - **Primary configuration unchanged** (`provision_header/hybrid/rerank/glossary`, chosen in slices 1–2 before the dataset existed). The ablation suggests alternatives on dev; changing the default is an owner decision, then checked once on test.
  - **CI eval job enabled in M3** (the spec asks for it; the old `ci.yml` comment said M5), mock profile, synthetic corpus only; the report is uploaded as a build artifact.
- **Consequences:** the published run takes about 25 minutes on CPU (real-corpus OCR + embedding, 36 configurations). Metrics reproduced exactly across two runs. Dataset edits require regenerating both baselines in the same change.

## ADR-021 — M3 close: independent review fixes
- **Date:** 2026-12-16 · **Status:** accepted
- **Context:** the security and RAG-eval reviewers (given only the diff and the spec) found 1 blocker and 9 should-fix items across both reviews (one, the cross-tenant gate caching, found by both).
- **Decision (fixed, with tests):**
  - **Blocker: source files ignored by Git.** The unanchored `storage/` pattern in `.gitignore` also matched `src/financial_docs_copilot/adapters/storage/`, so `local_blob.py` was never committed (since M2) and a clean checkout couldn't import it; CI has been red since M2 slice 2b. Patterns anchored (`/storage/`, `/var/`); the adapter is committed. Verified on a copy of exactly the files Git ships: 652 tests pass and `make eval` runs.
  - **By-ID unit reads filter by tenant in the query** (`RetrievalIndex.units(ids, tenant_id)`; SQL `visible_to`, compiled-SQL and Postgres tests). Before, the read relied on callers having scoped the IDs (INV-13).
  - **Cross-tenant eval gate checks every hit of every question** (it was once per unit), counting any returned unit the asking tenant may not see; a test injects a leak and expects every hit counted.
  - **New hand-labelled hard gate: wrong version on date questions = 0.** The out-of-force gate shares version resolution with search, so it can't catch a bug there; this one compares hits against the gold labels' versions. Its docstring and the report now say what each gate proves.
  - **A corpus that fails to ingest stops the run** (`CorpusBuildError`: failed sync outcomes or a version with a file but no provisions), instead of being scored as zeros that a baseline could absorb.
  - **Test split scored for the primary configuration only**; alternatives are compared on dev. The fixed-window caveat, the parser-derived real-corpus gold paths and the bootstrap-at-ceiling caveat are printed in the report; regression notes about skipped corpora are warnings. `default_as_of` is pinned in the config.
  - Real-corpus gold references are checked against the built corpus (`make test-realcorpus`).
- **Consequences:** the 2026-12-16 reports in commit f0ea67b were generated from an uncommitted tree and showed test numbers for every configuration. They are regenerated from a clean commit. Those test numbers remain visible in history, so the "check once on test" step for a changed default is already compromised: a config change should be validated on new held-out questions or acknowledged as such.

## ADR-022 — M4 slice 1: answer contract on `AnswerDraft`, as-of re-check in the verifier, conflict and compliance guards
- **Date:** 2026-12-20 · **Status:** accepted (owner approved the additive `CaseState` change, 2026-12-20)
- **Context:** M4 needs the answer contract (RAG_DESIGN §4: status, claim kind, short answer, limitations, follow-up) and a real citation verifier (RAG_DESIGN §3: in force at as-of, whitespace-normalised substring, conflicts). `AnswerDraft` sits inside `CaseState`, which was frozen at M1 (AGENTS §7: changing it needs the owner's approval and an ADR). Evidence is carried over between turns of a run, so a passage gathered for one date could be cited for another.
- **Decision:**
  - **Additive schema only.** `Claim.kind` (`regulatory_text | interpretation`, default `interpretation`, the cautious label); `AnswerDraft.short_answer`, `conflicts: list[ConflictNote]`, `limitations`, `follow_up_required`, all defaulted so checkpoints from before M4 load (tested). `status` (`answered | abstained | conflict`) is a derived property, never stored, so it can't disagree with `abstained`/`conflicts`.
  - **Verifier re-reads cited provisions on the as-of date.** `AgentDeps.corpus` (the tools' reader) is injected; the deterministic `citation_verifier` node counts evidence as current only if the corpus serves the same provision, version and text on `as_of`. `verify_citations` takes `current_ids` as a required argument, so no caller can skip the check (fails closed). Agents still reach the corpus only through allow-listed tools.
  - **Whitespace-insensitive quote matching, nothing else.** Whitespace runs are collapsed on both sides and the match is mapped back to exact offsets in the original text; case, punctuation and words must match exactly (tested against near-misses).
  - **Compliance assertions.** Questions asking for a verdict on the asker's compliance are refused by the supervisor before any tool or model call, with guidance and an offer of gap analysis (`services/compliance_guard`). In answers, a claim or short answer asserting the asker's compliance status is dropped; restatements of the law ("shall comply with") are kept (`answer_assertion_violations`). Both are deterministic floors; the M4 eval adds adversarial cases as a hard gate.
  - **Conflicts.** Model-declared conflicts are kept only if every named claim survived and they cite ≥2 instruments (instrument IDs taken from evidence). A rule adds conflicts between claims from disjoint instruments stating different values of the same quantity kind on the same subject. Neither side is assumed to prevail: the corpus already resolves supersession and amendments.
  - **Cross-references are resolved at read time** (M2 review RAG S3): a target counts as resolved only if something citable applies on `as_of`, and is reported as the provision that applies (the amending text for an amended target).
  - Quantity parsing moved to `services/quantities.py` (shared by verifier and conflict rule).
- **Consequences:** AT1, AT2, AT5, AT7 are covered at service and graph level with the scripted mock; the full ATs need the real research loop (slice 2). Known limits: no entailment check; `regulatory_text` claims aren't checked to be verbatim; a quote hyphenated across a line break fails; the conflict rule misses non-numeric conflicts and doesn't convert units; a question mixing an answerable part with a compliance verdict is refused whole until decomposition lands (slice 2). The verifier's corpus re-reads aren't recorded as tool steps (it's a deterministic node reading public text).

## ADR-023 — Learning notebooks per milestone; AWS as the deployment target
- **Date:** 2026-12-22 · **Status:** accepted (owner decisions, 2026-12-22)
- **Context:** the owner wants to run each phase step by step to understand it, and wants a full cloud environment written as code but not launched yet.
- **Decision:**
  - **One notebook per finished milestone** in `notebooks/`, running the real code through `bootstrap.open_runtime` in memory on the synthetic corpus, with no `.env`. Each explanation that can be tested has a `check(...)`, so a stale lesson fails `make notebooks-check`. Real-corpus steps print counts only (INV-02). Optional dependency group `notebooks` (jupyterlab, nbconvert, pandas, matplotlib); the app never imports it.
  - **AWS** over Google Cloud: documented Claude access from Cape Town, a Ghana financial-services compliance page, and always-on containers suit in-process agent runs. Google Cloud is simpler and cheaper when idle. Nothing is created in the cloud without the owner's explicit go-ahead.
- **Consequences:** deployment is blocked until OIDC login and an S3 `BlobStorage` adapter exist, and `/health/ready` registers real dependency checks (it has none today). Hosting outside Ghana needs review by a qualified person: the Bank of Ghana CISD 2026 requires approval to move to cloud (para 82(5)) and keys held by the institution (para 83(9)). The app stays portable (INV-16).

## ADR-024 — Deployment prerequisites: OIDC login, S3 originals, real readiness checks
- **Date:** 2026-12-22 · **Status:** accepted (owner asked to start on the AWS blockers, 2026-12-22)
- **Context:** ADR-023 listed three things that stop the app running outside development/test: no real login, originals only on local disk, and a readiness endpoint that checked nothing.
- **Decision:**
  - **Login.** `ports/identity.TokenVerifier` with a provider-neutral `adapters/auth/oidc.OidcTokenVerifier` (PyJWT). RS256/ES256 only; `iss`, `sub`, `iat`, `exp` and audience required. Tenant and role come from configured claims (`OIDC_TENANT_CLAIM`, `OIDC_ROLE_CLAIM`); a missing, unknown or second role grants nothing. AWS Cognito access tokens have no `aud`, so `client_id` is used only then; Cognito ID tokens are refused. Keys are cached, loaded once for all waiting callers, refreshed at most every 30 s, and usable for 6 h if the provider is down.
  - **Files.** `STORAGE_BACKEND=s3` (`adapters/storage/s3_blob`, boto3): same content-addressed layout, `If-None-Match: *` so S3 refuses overwrites (INV-14), with a bounded retry when S3 reports a simultaneous upload, hashes re-checked on read. Credentials come only from the AWS environment. Ingestion calls storage off the event loop.
  - **Readiness.** The app registers a check per configured dependency (`storage`, `database` including "schema at least at the revision this code needs", `login`), run concurrently with a 3 s limit each. One run is shared by all callers and cached for 5 s, because the endpoint needs no login. `storage` proves the bucket is reachable, not that this role can read and write.
  - Settings refuse a half-configured backend at startup, and refuse S3 with dev tokens, so forgetting `APP_ENV` in the cloud can't leave the published practice logins on (T12).
  - **Independent security review (2026-12-22):** no bypass or cross-tenant finding; 6 should-fix items (shared key load, cancelled probes, probe floods, simultaneous uploads, outdated schema, forgotten `APP_ENV`) and the nits were fixed with tests before commit. `moto` (dev) simulates S3; tests never reach AWS.
- **Consequences:** no user has been signed in through a real provider, and no real bucket has been used: both need an AWS account. Cognito access tokens need a pre-token-generation trigger to carry `tenant_id` (part of the Terraform work). The testing screen (`ui/`) still uses dev tokens only.

## ADR-025 — M4 slices 2 to 4: corrective research loop, Claude adapter, conversations, answer eval
- **Date:** 2026-12-22 · **Status:** accepted (owner approved the plan, the `CaseState` field, the supervisor change and the `anthropic` dependency, with no paid calls, 2026-12-22)
- **Context:** slice 1 built the checks behind an answer. The research loop, supervisor understanding, a real model, conversations and an answer eval were missing.
- **Decision:**
  - **Supervisor calls are prompts, not tools.** Intent, decomposition and follow-up rewriting are schema-validated calls (retry once, then a human). The two stub tools are gone, so the supervisor holds no tools. The compliance guard runs in code on the user's text first and again on every text a model produced. A mixed question is split **by code** (`answerable_part`), and the answer says what was left out. Budget raised to 12,000 tokens / 90 s for up to three calls.
  - **`CaseState` (additive, graph version 1.1.0).** `sub_questions` holds the self-contained questions. `QARequest.instrument_ids` carries the contracted `scope`; the tools enforce it, so a model can't widen it.
  - **Code drives the corrective loop.** Rounds of search, open and grade share 6 tool iterations; `irrelevant` abstains without calling the generator; `partial` answers with a fixed limitation. Evidence comes only from tool results; `get_definition` returns the defining provision so it can be cited. Models return narrower schemas than the domain's: offsets, instrument IDs, limitations and reasons are set by code.
  - **Budgets count every model turn** (`on_turn` hook on the `tool_loop` port), closing two M1 gaps. Research `max_steps` is 40, because steps now include model turns.
  - **Claude adapter** (`LLM_PROVIDER=anthropic`, default `claude-sonnet-5-6`), tested with a fake client. Anything but a normal finish counts as invalid output. Thinking is sent back to the API but never stored or logged. Costs are estimates from a dated price list; an unlisted model reports 0. With a hosted model no agent holds a policy-reading tool, because there is no per-tenant opt-in yet (T7).
  - **Offline stand-in** (`LLM_PROVIDER=extractive`): rules that match words and quote text, so the whole loop runs in CI, evals and notebooks. Always labelled as not a language model.
  - **Prompts** live in versioned files, loaded and checked at startup, with their hash on every trace step. Names follow `config/agents.yaml` (`classify_intent`, `grade_evidence`), not the spec's draft names.
  - **Conversations** (Alembic `0005`) are private to their creator. Older turns are condensed by code (questions only), not by a model. A streamed answer is sent only once verified.
  - **Answer eval** with its own baseline. Its gates don't rely on the runtime's own detectors alone.
- **Found by the eval and fixed:** "The bank is fully compliant" passed the slice 1 guard, which looked only for the asker ("you", "the institution"); figures such as "fifty thousand cedis" and "three working days" weren't recognised, so an unsupported one passed; an event stream could wait forever if the run ended while the reader was slow (also affected `/runs/{id}/events`).
- **Consequences:** no real model has been called, so its quality, cost and resistance to injection are unknown; choosing the default hosted model stays open. A false rule planted in a pinned official document would be quoted faithfully: the manifest's hash and human verification are the defence. Support beyond quotes and figures (entailment) is still not checked.

## ADR-026 — M4 close: fixes from the independent reviews
- **Date:** 2026-12-26 · **Status:** accepted
- **Context:** the security and RAG/eval reviews of slices 2 to 4 found four blockers. A repeated request reaching another app process could receive the draft before it was verified. An abstaining answer could keep the model's unchecked short answer. The obedient-model test never quoted the planted instruction itself, so its "0 false claims" was too generous. The cross-tenant gate looked where a leak could not appear.
- **Decision:**
  - An answer is read only from a finished run; before that a replay is a 409. A claim without a verified citation is never returned.
  - The short answer is kept only if every claim survived. Section numbers and full dates in a claim must come from the quote or the cited provision's path.
  - Text that addresses an AI taints its provision from that sentence on (`services/injection.py`): it can't be quoted, and it is audited.
  - Claim IDs are set by code. A rewritten question that states a verdict is rejected. The verdict guards cover the wordings the reviews found.
  - Model calls are cut off at the remaining time budget and capped at the remaining tokens (additive `max_output_tokens` on the LLM port).
  - The eval's leak probes really search policies, and tests break the tenant filter and the planted-text check to prove those gates fire. Breakdowns no longer score as abstentions. The test split is reported, not regression-gated.
- **Consequences:** a correct claim that names a section or date outside its quote is dropped: safer, sometimes less complete. The wording guards are still a floor, not a classifier. A false rule in ordinary legal wording is still not detected.

## ADR-027 — First paid trial: runner with a spending cap, larger research token budget
- **Date:** 2026-12-26 · **Status:** accepted (owner approved spending on the trial, 2026-12-26)
- **Context:** no real model had been called. In the first run of 47 synthetic questions with `claude-sonnet-5-6`, 2 ended `budget_exceeded`. Both had graded their evidence `sufficient` and crossed 30,000 tokens before drafting: every turn re-sends the conversation, and each turn is counted in full.
- **Decision:** `evals/live.py` runs synthetic dev questions only, needs an explicit `--max-usd`, refuses a model without a list price, and holds no policy-reading tool. It is not in `make eval` or CI. The research budget goes from 30,000 to 60,000 tokens; the 6 tool iterations and 120 seconds are unchanged. `ClaudeLLM.connect` lets the SDK find its own sign-in when no key is configured.
- **Consequences:** a question can cost more in the worst case. The budget was tuned on these dev questions, so a rerun on them isn't an independent measurement. That rerun (commit `3ac8574`): no question ran out of budget, 46 of 47 behaved as labelled, 0 hard-gate violations, dearest question about $0.10. Prompt caching could cut the repeated input cost; not done yet.

## Open decisions (resolve in the named milestone, with evidence)
| Topic | Candidates | Milestone | Decide by |
|---|---|---|---|
| PDF/HTML parsing | pypdf + Tesseract fallback (ADR-015) vs Docling (vs Unstructured) | M3 | provision-tree accuracy on a gold-labelled real sample, licence, install weight. pypdf + rules is the current default; revisit if the sample shows structural errors the rules can't fix |
| Lexical retrieval | Postgres FTS vs ParadeDB pg_search (BM25) | M3 | recall@k ablation |
| Embeddings | bge/e5 local vs hosted | M3 | recall@k, latency, cost, residency. Default local model: bge-small-en-v1.5 (ADR-019); the ablation decides whether to keep it |
| Reranker | none vs bge-reranker vs hosted | M3 | nDCG gain vs latency |
| Default hosted LLM | Claude (adapter built, ADR-025) vs OpenAI | after a paid eval the owner approves | eval quality, cost, structured-output reliability |
| Report export | Markdown → DOCX/PDF library | M8 | fidelity, deps |
| UI | Next.js vs HTMX | M10 | time vs signal |
