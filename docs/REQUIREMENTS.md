# Requirements

## Functional requirements

### FR-01 Upload and intake
- Accept PDF, PNG, and JPEG within configured size limits.
- Validate MIME type and file signature; reject unsupported or malformed files.
- Calculate content hash and use it for duplicate detection.
- Create an ingestion job with status and timestamps.
- Preserve original file without mutation.

### FR-02 OCR and parsing
- Extract text page by page.
- Preserve page number and, where supported, bounding boxes/coordinates.
- Record parser/OCR engine and version.
- Support a low-quality scan path and mark uncertain pages.
- Never silently discard pages.

### FR-03 Classification
- Classify documents against a configurable initial taxonomy:
  - loan_application
  - identity_document_synthetic
  - payslip
  - bank_statement_synthetic
  - collateral_document
  - guarantor_document
  - lending_policy
  - unknown
- Return confidence and evidence.
- Unknown/low-confidence documents go to review.

### FR-04 Structured extraction
- Extract only configured fields.
- Every extracted field includes value, source document, page, optional region, confidence, and validation status.
- Distinguish `not_found`, `unreadable`, `ambiguous`, and `extracted`.
- Validate types, dates, currency formats, and required fields.
- No inference to fill absent values.

### FR-05 Human verification
- Allow reviewer to accept, edit, or reject extracted fields.
- Record old/new value, reviewer identity, timestamp, and reason.
- Keep original model output for traceability.

### FR-06 Policy knowledge base
- Ingest policy documents with title, version, status, effective date, expiry date, owner, and access scope.
- Parse sections and preserve heading hierarchy.
- Support hybrid retrieval, metadata filters, reranking, and source citations.
- Detect potentially conflicting or superseded versions.

### FR-07 Evidence-backed review
- Generate a preliminary review pack containing:
  - application facts and their provenance,
  - required-document checklist,
  - missing/uncertain fields,
  - relevant policy clauses,
  - potential exceptions for human review,
  - unresolved questions,
  - explicit limitations.
- Every policy assertion must cite a source.
- Do not output an approval recommendation or final credit decision.

### FR-08 Audit and observability
- Record ingestion events, extraction versions, retrieval traces, model/prompt versions, reviewer corrections, and workflow transitions.
- Redact sensitive values from routine logs.
- Provide correlation IDs for each workflow.

## Non-functional requirements
- Reliability: retries must be safe and idempotent.
- Security: least privilege, access checks, encryption in transit/at rest in any deployed environment.
- Privacy: synthetic data only in development; define retention/deletion before any real pilot.
- Explainability: trace each extracted fact and policy claim to evidence.
- Maintainability: modular monolith, typed interfaces, automated tests.
- Cost awareness: track OCR, embedding, reranking, and LLM usage per document.
- Accessibility: reviewer must be able to correct errors without developer intervention.

## Non-goals
See README out-of-scope list. No autonomous credit decisions, customer-facing promises, or production integration in MVP.
