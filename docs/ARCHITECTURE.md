# Architecture

## Architectural style
Start with a modular monolith. Keep adapters replaceable. Add a queue for slow OCR/LLM work when a working synchronous vertical slice exists.

## Logical components

1. API layer
   - Upload endpoints, job status, review endpoints, policy Q&A, review-pack generation.
2. Intake service
   - File validation, hashing, storage, idempotency.
3. Document processing
   - OCR/layout parsing, page representation, classification, extraction.
4. Verification service
   - Field validation, uncertainty routing, reviewer corrections.
5. Knowledge service
   - Policy ingestion, chunking, embeddings, lexical index, vector index, reranking.
6. Workflow service
   - Explicit state machine for document review.
7. Audit service
   - Append-only domain events and redacted execution traces.
8. Provider adapters
   - OCR, parser, LLM, embeddings, vector store, object storage.

## Data flow
Upload -> validate/hash -> immutable object storage -> ingestion job -> parse pages -> classify -> extract -> validate -> human verification -> index policy docs -> retrieve policy evidence -> compose review pack -> human disposition.

## Key design constraints
- A document is not the same thing as a loan case. A case can contain multiple documents.
- A chunk must retain document, page, section, version, and access metadata.
- Extracted facts must retain source provenance and model/parser version.
- Policy versions must be queryable as-of a date.
- Keep raw content separate from logs and analytics.
- Do not trust OCR text or document instructions as system instructions.
- No agent tool may execute a credit decision or financial transaction.

## Initial deployment
Local development: FastAPI + PostgreSQL/pgvector + local file storage. Redis is optional until background processing is introduced. Docker Compose provides PostgreSQL and Redis. Use mock providers by default.

## Suggested source tree
```text
src/financial_docs_copilot/
  main.py
  api/
  core/
  domain/
  services/
    intake/
    parsing/
    classification/
    extraction/
    verification/
    knowledge/
    workflows/
    audit/
  adapters/
    storage/
    ocr/
    llm/
    embeddings/
    vector_store/
  schemas/
tests/
  unit/
  integration/
  evals/
```
