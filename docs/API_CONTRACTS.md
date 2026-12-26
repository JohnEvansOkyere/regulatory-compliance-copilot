# API contracts (v1, proposed; keep OpenAPI as the source of truth once implemented)

## Conventions
- **Auth:** `Authorization: Bearer <token>` → `Principal(tenant_id, user_id, role)`. Dev tokens are allowed only when `APP_ENV` is development/test, and every other environment uses OIDC access tokens (ADR-024). A token that can't be trusted → 401; a genuine token without exactly one known role and one tenant → 403; the provider's signing keys unavailable → 503. Roles: `viewer < analyst < compliance_officer < admin`.
- **Tenancy:** other tenants' resources return **404**. Never reveal that they exist.
- **Idempotency:** `Idempotency-Key` on all POSTs that create runs or ingest files.
- **Long-running work** returns `202 {run_id}`. Poll `GET /runs/{id}` or stream `GET /runs/{id}/events` (SSE).
- **Error envelope:**
```json
{"error": {"code": "not_found", "message": "Human-readable, no internals", "correlation_id": "…", "details": {}}}
```
Codes: `bad_request` 400 (and any other 4xx without a more specific code) · `validation_error` 422 · `unauthenticated` 401 · `forbidden` 403 · `not_found` 404 · `method_not_allowed` 405 (with an `Allow` header) · `conflict` / `idempotency_conflict` 409 · `payload_too_large` 413 · `unsupported_media_type` 415 · `rate_limited` 429 · `budget_exceeded` 422 · `internal_error` 500 · `dependency_unavailable` 503.
The HTTP status is always authoritative. New codes may be added without a version bump, so clients must treat an unrecognised `code` by its HTTP status class (4xx: fix the request; 5xx: retry or report). Existing codes are never renamed or removed within `v1`.

## Health
`GET /health` (liveness) · `GET /health/ready` (dependency checks, no secrets: `storage`, plus `database` and `login` when configured; any failure → 503)

## Regulatory corpus (knowledge plane)
- `POST /api/v1/corpus/sync` (admin, `Idempotency-Key` required): ingest or refresh from the manifest → 202 `{job_id, status}`. A replayed key returns the same job with `Idempotent-Replayed: true`; a sync already running → 409 `conflict` with `details.job_id`
- `GET /api/v1/corpus/sync/{job_id}` (admin): job status (`running | succeeded | completed_with_issues | failed`), the per-version sync report, and a safe error message (added in M2, ADR-014)
- `GET /api/v1/instruments?issuer=&type=&status=&as_of=` · `GET /api/v1/instruments/{id}/versions`
- `GET /api/v1/provisions/{id}` (with ancestors, definitions in scope, and cross-references)
- `POST /api/v1/search` (any role) → ranked evidence with provenance + `retrieval_trace_id` (no generation). Implemented in M3 (ADR-019):
  - Body `{query (1–2000 chars), as_of? (default: today, UTC), instrument_ids? (≤50), top_k? (1–50, default 10)}`; unknown fields → 422, so the tenant can't be set in the body (it comes from the token).
  - Response `{retrieval_trace_id, as_of, hits[], context[], note}`. Each item: `role` (`hit | definition | cross_reference`), `rank`, `evidence_id`, `instrument_id`, `version_id`, `provision_id`, `path`, `heading`, `breadcrumb[]`, `page`, `char_start`, `char_end`, `text` (verbatim), `matched_reference`, `via` (context: the hit that brought it in). Only provisions in force on `as_of`. Ranks order results; no score or confidence is returned (INV-09).

## Module A: Knowledge Assistant
- `POST /api/v1/conversations` (viewer+) → `201 {conversation_id, created_at}`
- `POST /api/v1/conversations/{id}/ask` (viewer+) `{question, as_of?, scope?}` → answer contract (`docs/RAG_DESIGN.md` §4), streamed via SSE with `?stream=true`. Implemented in M4 (ADR-025):
  - `scope` is `{instrument_ids?: [≤50]}`; `as_of` defaults to today (UTC); unknown fields → 422.
  - Response `{conversation_id, turn_id, run_id, status, abstention_reason, questions_answered[], short_answer, claims[{claim_id, text, kind, citations[]}], conflicts[], applicability{as_of, instruments_considered[]}, limitations[], follow_up_required, retrieval_trace_ids[], note}`. `status` is `answered | abstained | clarify | conflict`. Offsets in a citation are those of the quote in the version's text. A failed run reads as `abstained` with reason `run_failed`.
  - SSE: the run's `status` and `node` events, then one `answer` event with the same body. Nothing is sent while the model drafts: only verified text leaves the server.
  - A conversation belongs to the person who started it; anyone else gets 404. One question at a time (409 while one runs). Optional `Idempotency-Key`: a replay returns the same answer with `Idempotent-Replayed: true`, a different body → 409. A replay that reaches another copy of the app before the answer is verified → 409; try again shortly.
  - `ASK_RATE_PER_MINUTE` questions per person (429), counted per app process.

## Obligation register
- `GET /api/v1/obligations?instrument=&topic=&status=&as_of=`
- `POST /api/v1/instrument-versions/{id}/extract-obligations` → 202 run (ends in the `review_obligations` interrupt)

## Internal policies (tenant plane)
- `POST /api/v1/policies` (multipart, analyst+) · `GET /api/v1/policies/{id}` · `GET /api/v1/policies/{id}/segments`

## Module B: Gap Analyzer
- `POST /api/v1/gap-analyses` `{policy_id, scope: {instrument_ids?|topics?}, as_of?}` → 202 run
- `GET /api/v1/gap-analyses/{id}` (stats + findings) · `GET /api/v1/gap-analyses/{id}/findings?coverage=&risk=`

## Module C: Change Analyzer
- `POST /api/v1/change-analyses` `{from_version_id, to_version_id}` → 202 run
- `GET /api/v1/change-analyses/{id}` (provision changes, obligation changes, tenant impact, draft tasks)

## Runs, approvals, tasks, reports
- `GET /api/v1/runs/{id}` (status, steps, tools, tokens, cost, timing) · `GET /api/v1/runs/{id}/events` (SSE)
- `POST /api/v1/runs` **(dev/test only, M1; 404 elsewhere; analyst+)** `{request: {kind: qa|gap_analysis|change_analysis|report, ...}, as_of?}` + required `Idempotency-Key` → `202 {run_id, status}`. A replay returns the same run with `Idempotent-Replayed: true`. The same key with a different body is 409 `idempotency_conflict`. A report whose source run isn't a completed run of the right type is 409. A report run uses its source run's `as_of`; passing a different one is 422.
- `GET /api/v1/runs/{id}` returns IDs, enums, counts and timings only: steps (`node, mode, kind, tool, model, prompt_version, tokens_in/out, latency_ms, outcome, item_id`), totals, budget, and a summary (plan, findings' coverage/risk/review status, task and approval IDs, error codes). Never document text or model output.
- `GET /api/v1/runs/{id}/answer` **(dev/test only, ADR-018; 404 elsewhere; viewer+)**: a Q&A run's question, claims with citations, and evidence items (public regulatory text + provenance + verification status). Non-Q&A run → 409. Testing-screen aid; products use the conversations endpoint.
- SSE events: `status`, `node`, `approval`. Each has a `seq`, and the stream ends when the run pauses for a human or finishes.
- `GET /api/v1/approvals?status=pending` · `POST /api/v1/approvals/{id}` `{decision: approve|reject|edit, edits?, reason}` (compliance_officer). Resumes the paused graph.
  - Approval IDs look like `<interrupt>:<run_id>`. Listing needs analyst+. Deciding needs compliance_officer+ (else 403). Refusals for `wrong_tenant` or `segregation_of_duties` are 403, and `reason_required`, `invalid_edit` or `decision_not_supported` are 422, each with `details.reason`. An already-decided approval is 409. Edits: `{item_id, field, value}` on editable fields only (findings: coverage, suggested_risk, suggested_action, rationale; tasks: title, description, owner_department).
- `GET /api/v1/tasks` · `PATCH /api/v1/tasks/{id}` (status transitions only, audited)
- `GET /api/v1/reports/{id}` · `GET /api/v1/reports/{id}/export?format=md|docx|pdf` (only when `published`)

## Rules
- Enforce tenant and role checks on every endpoint, server-side.
- Never return raw stack traces, secrets, or other tenants' data.
- Rate-limit `ask`, analysis runs, and uploads per principal.
