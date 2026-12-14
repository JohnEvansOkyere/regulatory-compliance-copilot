# Initial API contracts

These are proposed contracts. Refine them during implementation and keep OpenAPI current.

## Health
- `GET /health` -> service status and dependency status (do not expose secrets).

## Documents
- `POST /api/v1/documents` multipart upload -> `{document_id, ingestion_job_id, status}`
- `GET /api/v1/documents/{document_id}` -> metadata and current status
- `GET /api/v1/jobs/{job_id}` -> stage, timestamps, safe error summary
- `GET /api/v1/documents/{document_id}/pages` -> page text/provenance for authorised reviewer

## Cases
- `POST /api/v1/cases` -> create synthetic review case
- `POST /api/v1/cases/{case_id}/documents/{document_id}` -> associate document with case
- `GET /api/v1/cases/{case_id}` -> case summary

## Verification
- `GET /api/v1/cases/{case_id}/fields` -> extracted fields and status
- `PATCH /api/v1/fields/{field_id}/verification` -> reviewer correction/acceptance with reason

## Knowledge
- `POST /api/v1/policies` -> ingest sample policy
- `POST /api/v1/knowledge/query` -> policy answer with citations and abstention metadata

## Review
- `POST /api/v1/cases/{case_id}/review-pack` -> generate draft pack
- `GET /api/v1/review-packs/{review_pack_id}` -> retrieve pack
- `POST /api/v1/review-packs/{id}/human-disposition` -> record human disposition and rationale

## API rules
- Require authentication in any shared/deployed environment.
- Enforce tenant and role access on every endpoint.
- Use idempotency keys for upload/job creation where appropriate.
- Return stable error codes and correlation IDs.
- Never return raw stack traces or secrets.
