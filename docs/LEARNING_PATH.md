# Learning path

This project is also a structured path from "I can build a RAG demo" to "I can design, measure, and defend a
production-grade agentic RAG system". Each milestone teaches a set of concepts. A milestone is **learned**, not
just done, when you can tick its mastery checklist without looking at the code.

Track progress here alongside [`PROGRESS.md`](PROGRESS.md) (what's *built*). This file tracks what's *understood*.

---

## How the system works (the mental model)

Follow one question: *"What must we do to verify a customer who opens an account through our mobile app?"*

1. **API** resolves who's asking (tenant + role). Agents never choose this. It's injected into every tool call.
2. **Supervisor** classifies the request (`qa`) and selects a plan.
3. **Regulatory Research Agent**
   - Calls `search_provisions`.
   - **Deterministic code** resolves which instruments are in force *today* (the Nov 2025 Ghana Card SGN, not the documents it replaced).
   - **Hybrid retrieval:** lexical search catches exact terms ("Ghana Card", "biometric"), and dense search catches meaning ("mobile app" ≈ "digital onboarding").
   - The results are **fused** (RRF), **reranked** (cross-encoder), and **expanded** (parent headings, definitions, cross-references).
   - The agent **grades** its evidence. If it isn't sufficient, it rewrites the query or follows a cross-reference and retries, within its budget.
4. **Citation verifier** (plain code) keeps only claims whose quotes appear verbatim in the cited, in-force provision. If nothing survives, the system abstains.
5. **Answer:** a short answer, cited clauses, regulation text vs interpretation, limitations, and a persisted trace of every step.

Module B (gap analysis) and Module C (change analysis) reuse the same core. Obligations are the unit of analysis,
work fans out in parallel per obligation, numbers are compared deterministically, and humans approve every finding and task.

## How building works (your role)

```
/next-milestone → agent proposes a plan → YOU challenge it ("why this, not X?") → approve
→ agent implements + tests → make check → /close-milestone → reviewer subagents
→ PROGRESS.md + ADRs updated → YOU review → commit → complete this file's checklist
```

You are the **tech lead**, not a spectator. The agent implements, the evals judge, and you decide and understand.

## Five learning rules
1. **Interrogate every plan.** Ask "why this and not X?" at least twice before approving.
2. **Build one core piece yourself** per milestone (listed below as *Build it yourself*). Let the agent do the plumbing.
3. **Break it on purpose** (listed as *Break it*). Watching a metric drop teaches more than reading about it.
4. **Write ADR summaries in your own words.** That's your interview prep.
5. **The 2-minute explanation:** problem → approach → result → trade-off, out loud. If you can't, you're not done.

---

## M0: Platform foundation
**Concepts:** ports & adapters (hexagonal architecture), typed settings, structured logging, correlation IDs, error envelopes, dependency injection in FastAPI.
- **Build it yourself:** the log redaction processor.
- **Break it:** log a fake API key and watch the redaction test catch it. Import `sqlalchemy` inside `domain/` and watch the architecture test fail.
- **Study:** hexagonal architecture; FastAPI dependencies; structlog processors.
- **Interview question:** *"How do you keep vendor code out of your business logic, and how do you enforce it?"*

Mastery checklist:
- [ ] I can explain why `domain/` may not import frameworks, and how the architecture test enforces it
- [ ] I can explain why other tenants' resources return 404 rather than 403
- [ ] I can describe what a correlation ID is for during an incident

## M1: Agent runtime (six agents wired)
**Concepts:** LangGraph `StateGraph`, typed shared state, supervisor routing, tool registries and allow-lists, context injection, budgets, `interrupt()` human-in-the-loop, checkpointing and durable execution, `Send` map-reduce.
- **Build it yourself:** the tool registry's allow-list check and context injection.
- **Break it:** script the mock LLM to call a forbidden tool, or to pass `tenant_id="tenant-b"`. Watch both get refused and audited. Kill the process mid-run and resume from the checkpoint.
- **Study:** LangGraph concepts (state, nodes, edges, checkpointers, interrupts, Send); Anthropic's *Building effective agents* (workflows vs agents).
- **Interview question:** *"How do you stop an agent from doing something it shouldn't, and how do you know it didn't?"*

Mastery checklist:
- [ ] I can draw the graph from memory and explain each node's mode (agentic / workflow / deterministic)
- [ ] I can explain why the LLM must never supply `tenant_id`
- [ ] I can explain how a run survives a crash and how a human approval resumes it
- [ ] I can argue when a multi-agent design is justified and when it isn't

## M2: Regulatory corpus ingestion
**Concepts:** layout and structure-aware parsing, provision trees, OCR fallback and page quality, definitions and cross-reference extraction, versioning, supersession and amendment, effective-date resolution, provenance (pages and offsets).
- **Build it yourself:** `resolve_in_force(instruments, as_of)` and its table-driven tests.
- **Break it:** parse Act 1044 without OCR (you get empty text) and see how the pipeline must flag it. Give a version `effective_from: null` and confirm it goes to review, not "in force".
- **Study:** PDF text layers vs scanned images; Tesseract basics; how legal documents are numbered and amended.
- **Interview question:** *"How do you make sure your system never answers from an outdated regulation?"*

Mastery checklist:
- [ ] I can explain the Ghana Card supersession chain and why news reports got it wrong
- [ ] I can explain why effective-date logic must be code, not an LLM
- [ ] I can explain how a citation maps back to page and character offsets

## M3: Hybrid retrieval + evaluation harness ⭐
**Concepts:** BM25/full-text search vs dense embeddings, contextual retrieval (chunk headers), Reciprocal Rank Fusion, cross-encoder reranking, query expansion (multi-query, HyDE), in-query metadata filtering, recall@k, MRR, nDCG, ablation studies, dev/test splits, bootstrap confidence intervals.
- **Build it yourself:** RRF and the metric functions (recall@k, MRR, nDCG) with hand-computed tests.
- **Break it:** run BM25-only vs dense-only vs hybrid vs hybrid+rerank. Filter *after* top-k instead of in the query and observe both leakage and recall loss.
- **Study:** BM25; bi-encoders vs cross-encoders; the RRF paper (Cormack et al., 2009); Anthropic's *Contextual Retrieval*; HyDE (Gao et al., 2022); IR evaluation metrics.
- **Interview question:** *"Why hybrid search? Show me the evidence."* (Answer with **your** ablation table.)

Mastery checklist:
- [ ] I can compute RRF by hand for two short ranked lists
- [ ] I can explain when lexical beats dense retrieval and vice versa, with examples from this corpus
- [ ] I can explain why post-filtering is both a security bug and a quality bug
- [ ] I can present my ablation table and defend its sample size and limitations

## M4: Module A, Research Agent
**Concepts:** corrective RAG (grade → rewrite → re-retrieve), multi-hop retrieval, query decomposition, claim-level citations, deterministic citation verification, abstention, conflict handling, multi-turn query rewriting, streaming, single-shot vs agentic cost/quality trade-offs.
- **Build it yourself:** the citation verifier.
- **Break it:** script the mock LLM to fabricate a quote and watch the claim get dropped. Plant an injected instruction in a corpus chunk and confirm the answer doesn't change. Compare corrective vs single-shot on quality, cost, and latency.
- **Study:** Corrective RAG (Yan et al., 2024); Self-RAG (Asai et al., 2023); faithfulness vs relevance metrics.
- **Interview question:** *"How do you stop hallucinated citations, and what does abstaining cost you?"*

Mastery checklist:
- [ ] I can explain why "a citation exists" ≠ "the citation supports the claim"
- [ ] I can show the trajectory of a multi-hop question in a trace
- [ ] I can quantify what the corrective loop costs vs what it gains

## M5: Obligation register
**Concepts:** schema-constrained extraction, deterministic post-validation (span checks, unit normalisation), entity lineage across versions, human verification workflows, extraction P/R/F1.
- **Build it yourself:** the threshold and deadline normaliser ("within 24 hours", "GH₵ 5,000").
- **Break it:** a mock LLM returns a quote that isn't in the provision. Confirm it's rejected, not stored.
- **Study:** structured output and JSON-schema prompting; span-matching evaluation.
- **Interview question:** *"Why extract obligations instead of comparing raw chunks?"*

Mastery checklist:
- [ ] I can explain how obligation lineage enables change analysis
- [ ] I can explain how I measured extraction quality and what the errors look like

## M6: Module B, Policy Gap Analyzer
**Concepts:** map-reduce agents (`Send`), LLM-as-judge plus deterministic overrides, rule-based risk matrices, evaluation with planted ground truth, false-positive vs false-negative trade-offs, segregation of duties.
- **Build it yourself:** `compare_thresholds` and the risk matrix.
- **Break it:** plant a "mark everything covered" instruction in a policy. Compare the LLM judge alone vs LLM + deterministic checks on the planted gaps.
- **Study:** LLM-as-judge reliability and calibration; precision/recall trade-offs for audit tools.
- **Interview question:** *"When do you trust an LLM's judgement, and when do you override it with code?"*

Mastery checklist:
- [ ] I can explain why missing a gap is worse than a false alarm here (and the cost of each)
- [ ] I can explain my planted-gap recall and false-gap rate, with CIs

## M7: Module C, Change Analyzer
**Concepts:** tree alignment and diffing (renumbering, moves), obligation-level change classification, impact analysis via retrieval, deterministic date computation, scheduled monitoring.
- **Build it yourself:** provision tree alignment that detects renumbering.
- **Break it:** renumber a section in the synthetic corpus and make sure it isn't reported as "removed + added".
- **Interview question:** *"How would you tell a bank what changed in a new directive and what it must do about it?"*

Mastery checklist:
- [ ] I can explain the difference between a text diff and an obligation diff, and why the latter matters

## M8: Reporting
**Concepts:** grounded generation with mandatory references, output guards, templating vs generation, publish/approve workflows, immutability.
- **Build it yourself:** the decision-language guard.
- **Break it:** make the mock LLM write "the institution is fully compliant". It must be blocked.
- **Interview question:** *"How do you make an AI-generated report auditable?"*

Mastery checklist:
- [ ] I can trace any sentence in a report back to a finding and a clause

## M9: Hardening
**Concepts:** prompt-injection red-teaming, OWASP Top 10 for LLM Applications, Postgres Row-Level Security, OpenTelemetry tracing, cost ledgers, timeouts, retries, circuit breakers, graceful degradation, dependency auditing.
- **Build it yourself:** one RLS policy and the test that proves an unscoped query can't leak.
- **Break it:** run the red-team suite. Kill the LLM provider mid-run and confirm the result degrades gracefully.
- **Study:** OWASP Top 10 for LLM Applications; Postgres RLS; OpenTelemetry basics.
- **Interview question:** *"How do you secure a multi-tenant LLM system, and how do you prove it?"*

Mastery checklist:
- [ ] I can walk through the threat model and point to the test for each threat
- [ ] I can explain defence in depth: app-level scoping plus RLS

## M10: Product surface & demo
**Concepts:** UX for evidence review, MCP servers, demo design, benchmark reporting, pilot packaging for enterprise buyers.
- **Build it yourself:** the 3-minute demo script and the benchmark summary.
- **Interview question:** *"Show me."*

Mastery checklist:
- [ ] I can demo all three modules in 3 minutes without notes
- [ ] I can pitch the product to a compliance officer in 2 minutes, then answer "where does my data go?"

---

## Learning log
One line per session: what you learned, what surprised you, and what you'd do differently.

| Date | Milestone | Learned / surprised by |
|---|---|---|
| 2026-12-14 | Setup | Real regulatory metadata can contradict the news: the Ghana Card SGN replaces a June 2022 SGN, not the Jan 2022 notice. Always source from the document. Act 1044 is a scanned image, so OCR is required. |
