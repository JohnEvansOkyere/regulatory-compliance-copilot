# M3 — Hybrid, time-aware retrieval + evaluation harness

**Status:** not started · **Depends on:** M2 · **Implements:** FR-03 · AC-04, AC-05, AC-14

## Goal
Retrieval only, no answer generation: measure and tune it in isolation. Build the eval harness that every later milestone reuses.
This milestone's report is the first headline artefact of the portfolio.

## In scope
- **Retrieval units** (`docs/RAG_DESIGN.md` §1.4): leaf provisions with **contextual headers**, token-budget splits, and metadata.
- **Indexes:** Postgres FTS (tsvector over contextualised text) + pgvector HNSW. Local embeddings via sentence-transformers, and hash-based mock embeddings for unit tests.
- **Pipeline** `services/retrieval`:
  1. scope resolution: in-force versions ∩ visibility, **in-query**
  2. direct provision-reference lookup
  3. optional expansion: multi-query, HyDE, glossary
  4. lexical + dense top-k
  5. RRF
  6. optional cross-encoder rerank
  7. context expansion: ancestors, definitions, one cross-reference hop
  8. `EvidenceItem`s + `RetrievalTrace`
- **Tool made real:** `search_provisions`. **API:** `POST /api/v1/search`.
- **Eval harness** (`financial_docs_copilot/evals`, `make eval`): loaders, metric functions (unit-tested), ablation runner from `config/evals/retrieval.yaml`, bootstrap CIs, and a Markdown + JSON report writer. Hard gates exit non-zero. Enable the CI `eval` job (mock embeddings in CI, local embeddings for the published report).
- **Datasets:** `reg_qa.v1` dev/test (see EVALUATION_PLAN), over both the synthetic regulator and the real corpus. Questions include Ghanaian phrasing (MoMo, agent banking, EMI, PSP, susu, Ghana Card).

## Acceptance tests
- **M3-AT1** `as_of` before and after an amendment returns the correct version's provision. Drafts are never returned.
- **M3-AT2** Superseded or not-yet-effective provisions are never returned as in force across all configs (hard gate).
- **M3-AT3** A tenant-a query never returns tenant-b policy units (seed both in tests), and filtering happens in SQL. A test asserts the generated query contains the filter.
- **M3-AT4** A direct reference query ("section 12(3)(b) of the Act") returns that provision at rank 1.
- **M3-AT5** RRF and every metric function are unit-tested against hand-computed cases, including empty gold sets and ties.
- **M3-AT6** `make eval` produces an ablation report covering unit strategy × retriever × rerank × expansion, with dataset/manifest hashes, model versions, p50/p95 latency, and 5 failure cases. README links it.
- **M3-AT7** The baseline report is committed and the regression gate compares against it.

## Pitfalls
Post-filtering after top-k is forbidden (it leaks and it hurts recall). Never tune on `test`. Rerank scores aren't confidence.
