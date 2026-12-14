# RAG design

## Goal
Answer questions about approved sample lending policies and produce policy evidence for review workflows. The system must abstain when it cannot retrieve adequate evidence.

## Ingestion
1. Parse document with layout-aware parser.
2. Preserve title, headings, tables, page numbers, and effective/version metadata.
3. Normalise text while retaining original text and provenance.
4. Split by semantic structure (heading/section first), then token limits.
5. Create child chunks for retrieval and parent sections for context expansion.
6. Index lexical terms and dense embeddings.
7. Store access, status, version, effective-date, and document-type metadata.

## Retrieval pipeline
1. Query normalisation / spelling correction (preserve legal and policy terms).
2. Intent classification: policy lookup, compare versions, case fact, or unsupported request.
3. Metadata filtering: tenant, access scope, approved status, effective date/as-of date.
4. Parallel lexical BM25 and dense retrieval.
5. Reciprocal-rank fusion or calibrated fusion.
6. Deduplicate and expand selected child chunks to parent context.
7. Rerank candidates.
8. Optional query decomposition for multi-part questions.
9. Context assembly with source identifiers and strict token budget.
10. Answer generation constrained to evidence.
11. Citation validation: each cited source exists and supports the claim.
12. Abstain or ask a clarifying question when evidence is insufficient.

## Chunk metadata
- tenant_id
- document_id
- document_title
- policy_code
- version
- status
- effective_from / effective_to
- page_number
- section_path
- chunk_id
- source_hash
- access_scope

## Answer format
- Short answer
- Evidence (quoted/paraphrased policy clause with title, version, page/section)
- Applicability / as-of date
- Ambiguity or conflict
- What the system cannot determine
- Human follow-up required

## Important distinctions
- Similarity score is not answer confidence.
- A citation existing is not proof that it entails the claim.
- OCR text can be wrong; preserve scan/page reference.
- Do not merge contradictory policy versions without flagging conflict.
- A newer document is not automatically effective unless metadata supports that.
- No unsupported regulatory interpretation. This MVP uses synthetic lending policies, not legal advice.

## Retrieval experiments
Compare:
- fixed-size vs structure-aware chunking
- dense-only vs BM25-only vs hybrid
- no reranker vs reranker
- child retrieval vs parent retrieval
- with/without metadata filters
- original query vs query rewriting/decomposition

Record dataset version, config, metrics, and qualitative failure cases.
