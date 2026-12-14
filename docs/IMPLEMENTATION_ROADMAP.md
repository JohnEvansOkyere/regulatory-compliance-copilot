# Implementation roadmap

Work milestone by milestone. Each milestone must have tests, docs, and a demo checkpoint.

## Phase 0 — Repository foundation
- Inspect repository and confirm runtime/tool versions.
- Create package layout, settings, logging, FastAPI app, health endpoint.
- Add Ruff, pytest, type-check configuration.
- Add Docker Compose for PostgreSQL/pgvector and Redis.
- Add `.env.example` and local setup docs.
**Exit:** app starts locally; health endpoint and tests pass.

## Phase 1 — Document intake vertical slice
- Upload endpoint with file validation, hashing, idempotency.
- Local immutable storage adapter.
- Document/job domain models and persistence.
- Status endpoint and basic tests.
**Exit:** upload a synthetic PDF/image and retrieve its job status.

## Phase 2 — OCR and page provenance
- Integrate layout-aware parser adapter.
- Extract page text and layout metadata.
- Add OCR fallback for image-only scans.
- Build degraded-scan fixtures and tests.
**Exit:** sample pack parsed page-by-page with source provenance and failures visible.

## Phase 3 — Classification and structured extraction
- Add document taxonomy.
- Add schema-constrained extraction provider interface.
- Validate field formats deterministically.
- Store extraction versions and field provenance.
**Exit:** synthetic pack yields reviewable structured fields; uncertainty is not hidden.

## Phase 4 — Human verification
- Build reviewer API and simple UI or CLI.
- Accept/edit/reject fields with audit events.
**Exit:** reviewer correction is persisted and traceable.

## Phase 5 — Policy RAG
- Ingest synthetic lending policies.
- Structure-aware chunking and metadata.
- Hybrid retrieval, fusion, parent expansion, reranking.
- Citation-aware answer generation and abstention.
**Exit:** evaluation set demonstrates measurable retrieval and citation behavior.

## Phase 6 — Review workflow
- Required-document rules.
- Policy evidence mapping.
- Review-pack generation.
- Human disposition checkpoint.
**Exit:** full synthetic loan pack flows from upload to human-reviewed pack.

## Phase 7 — Evaluation and hardening
- Build regression suite and experiment runner.
- Add prompt-injection and tenant-isolation tests.
- Add tracing, cost metrics, failure recovery.
- Document limitations and demo script.
**Exit:** reproducible benchmark report and recorded demo.

## Phase 8 — Optional interface and integrations
- Add polished web UI.
- Add optional provider integrations behind adapters.
- Only add external systems after a validated use case and security review.
**Exit:** demonstrator is easy to use without weakening core controls.

## Rule
Do not skip to agents or frontend polish before the document-to-evidence vertical slice works.
