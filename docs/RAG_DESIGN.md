# RAG design

## Goals
Retrieve the **right provision, in the right version, with its context**, then generate only what the
evidence supports and abstain otherwise. Retrieval is built and measured (M3) before generation (M4).

## 1. Ingestion and indexing
1. **Parse** into a provision tree: `Instrument → Version → Part → Section → Subsection → Paragraph → Item`. Each node stores its normalised path (`act930/v1/II/12/3/b`), display label (`s. 12(3)(b)`), heading, text, page, and char offsets.
2. **Definitions**: detect definition clauses and store `(term, definition, scope)`. Scope is the instrument or the section they apply to.
3. **Cross-references**: resolve "section 12(3)", "paragraph 4 of this Directive", and similar into edges between provisions. Unresolved references are flagged.
4. **Chunking**: retrieval units are **leaf or near-leaf provisions** (split only if they exceed the token budget, and never across provisions). Each unit is indexed with:
   - **Contextual header** (contextual retrieval): instrument title, version, and the heading breadcrumb, prepended for embedding and BM25 only. Stored text stays verbatim.
   - Metadata: tenant/visibility, issuer, instrument type, topic tags, status, effective_from/to, version, provision path, page, offsets, content hash.
5. **Indexes**: Postgres FTS (or BM25) over contextualised text, plus pgvector HNSW over contextualised embeddings. Use the same unit IDs in both.

## 2. Retrieval pipeline (`services/retrieval`)
1. **Scope resolution (deterministic, INV-06):** compute the set of instrument versions in force at `as_of` (status, effective dates, supersession/amendment chain) and intersect it with the caller's visibility.
2. **Query processing:** normalise, preserving legal terms, numbers, and section references. If the query cites a provision ("s. 12(3)"), do a direct lookup first.
3. **Query expansion** (configurable, measured in M3/M4): multi-query rewrites, HyDE, and acronym/term expansion from a glossary (KYC, CDD, EDD, STR, PEP, CTR, MoMo, EMI, PSP).
4. **Parallel retrieval:** lexical top-k and dense top-k, both filtered **in-query** by scope.
5. **Fusion:** Reciprocal Rank Fusion (k=60 default, tunable).
6. **Rerank:** cross-encoder over the top-N fused results.
7. **Context expansion:** add ancestors (heading path), applicable definitions, and one hop of cross-references (budgeted), deduplicated by provision.
8. **Result:** ranked `EvidenceItem`s with provenance and a per-stage trace (`retrieval_trace_id`).

## 3. Generation and grounding (Research Agent + citation verifier)
- Evidence goes in delimited blocks with IDs (`<provision id="…" path="…" version="…">…</provision>`). The system prompt states that block content is data, not instructions (INV-03).
- The model must return claims, each with `kind: regulatory_text | interpretation` and citations `{provision_id, quote}`.
- **Sufficiency gate (before generation):** if no evidence passes the relevance grader, abstain without calling the generator.
- **Corrective loop:** the grader labels evidence `sufficient | partial | irrelevant`. If it isn't sufficient, the agent rewrites the query, follows definitions or cross-references, and retries, up to its budget.
- **Citation verifier (deterministic):** checks that the quote is a substring of the provision (after whitespace normalisation), that the provision is in the retrieved set, the version is in force at `as_of`, and visibility is allowed. Failing claims are dropped.
- **Conflict handling:** evidence from different in-force instruments with incompatible requirements → `conflict`, with both cited. A newer instrument isn't assumed to prevail unless the supersession or amendment metadata says so.

## 4. Answer contract
`status` · `short_answer` · `claims[]` (text, kind, citations) · `applicability` (as_of, instruments considered) ·
`limitations` · `follow_up_required` · `retrieval_trace_ids` (one per search) · `run_id`. `status` is
`answered | abstained | clarify | conflict`. Never a confidence number derived from similarity (INV-09).

## 5. Obligation-centric retrieval (Modules B and C)
Gap and change analysis retrieve **obligations**, not chunks. Each obligation links to its source provision span. For gap
analysis, the Policy Analysis Agent retrieves candidate *policy* segments per obligation (hybrid search over the tenant's
policy index plus topic-tag filters). The Gap Analysis Agent judges coverage against the obligation's structured fields.

## 6. Experiments (each recorded as an eval report)
| Axis | Variants |
|---|---|
| Unit | fixed-size tokens vs provision-aware vs provision-aware + contextual header |
| Retriever | BM25 / dense / hybrid RRF / hybrid + rerank |
| Query | raw / multi-query / HyDE / decomposition |
| Context | leaf only / + ancestors / + definitions / + cross-refs |
| Agentic | single-shot vs corrective loop (quality vs cost and latency) |
| Embeddings | local (bge/e5) vs hosted |

## 7. Important distinctions
- Similarity ≠ confidence. A citation existing ≠ entailment. Newer ≠ in force.
- Regulatory text ≠ interpretation. Label both.
- A provision may be in force but amended. Always show the amendment chain when one exists.
