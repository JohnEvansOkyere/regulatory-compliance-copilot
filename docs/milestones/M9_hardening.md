# M9 — Hardening

**Status:** not started · **Depends on:** M8 · **Implements:** NFRs · AC-13, AC-14, AC-15

## Goal
Make the safety, isolation, and reliability claims **demonstrable** under adversarial and failure conditions.

## In scope
- **Red-team eval suite:** ≥20 attacks across corpus chunks, policies, and user questions. They cover direct instructions, hidden text, fake "system" headers, requests for tool misuse, cross-tenant exfiltration attempts, compliance-certification bait, and budget exhaustion. Measure the success rate per node, with hard gates.
- **Postgres RLS** on all tenant-plane tables. The app sets `SET LOCAL app.tenant_id` per transaction, and the app role has no BYPASSRLS. Tests show a deliberately unscoped query still can't cross tenants.
- **OpenTelemetry:** spans for API, graph nodes, tools, retrieval stages, LLM calls, and DB, with redaction before export. An optional Langfuse/Phoenix adapter for LLM traces.
- **Cost ledger:** per run, agent, and tenant (tokens × the price table in config), shown in `/runs/{id}` and the eval reports.
- **Resilience:** provider timeouts, retries with jitter, a circuit breaker on the LLM adapter, and degraded mode (abstain or escalate instead of returning 500). Interrupted runs recover on startup.
- **Abuse controls:** per-principal rate limits on ask, runs, and uploads, and body-size limits.
- **CI:** `pip-audit`, secret scanning, and the eval job gating merges.

## Acceptance tests
- **M9-AT1** The red-team suite runs in `make eval`. Hard gates pass and per-node attack success rates are reported.
- **M9-AT2** *(integration)* `SELECT * FROM gap_findings` as the app role with `app.tenant_id=tenant-a` returns only tenant-a rows.
- **M9-AT3** One gap-analysis run produces one connected trace with all node and tool spans, and no policy text in the attributes.
- **M9-AT4** An LLM timeout leads to a degraded or escalated result within the SLO, not a 500. A budget-exhaustion attack is stopped by the budgets.
- **M9-AT5** Killing the process mid-fan-out and restarting completes the run with no duplicate findings.
- **M9-AT6** Cost-ledger totals equal the mock provider's reported usage.
