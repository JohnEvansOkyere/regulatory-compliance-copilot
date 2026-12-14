# M7 — Module C: Regulatory Change Analyzer (Monitoring Agent made real)

**Status:** not started · **Depends on:** M6 · **Implements:** FR-07 · AC-11

## Goal
Given two versions of an instrument, or a newly published one, show what changed at the **obligation** level, which
internal policy sections are affected for each tenant, and draft remediation tasks for human approval.

## In scope
- **Provision diff** (deterministic):
  - Align the trees by path, heading, and text similarity, handling renumbering and moves.
  - Classify each change as added, removed, modified, moved, or renumbered, with a word-level diff.
- **Obligation diff:** compare obligations across versions via `lineage_id`. An LLM classifies each change as new, removed, tightened, relaxed, or clarified (`prompts/monitoring/classify_change.v1.md`), and the threshold and deadline deltas are computed deterministically.
- **Impact:** for each changed obligation, retrieve affected policy segments in the caller's tenant, with departments taken from policy metadata.
- **Draft tasks:** a title, linked obligation change, affected policy section, suggested department, and suggested due date (= effective date − configurable lead time, computed deterministically). The `approve_tasks` interrupt runs before any task exists.
- **Monitoring:** `check_sources` (a scheduled job, opt-in) compares manifest sources against new documents by hash and queues change analyses. It only notifies inside the app and sends no external messages.
- **API:** `POST /change-analyses`, `GET /change-analyses/{id}`, `GET /tasks`, `PATCH /tasks/{id}`.
- **Evals:** `change_cases.v1`, covering provision-change P/R, obligation-change type accuracy, and impacted-policy recall.

## Acceptance tests
- **M7-AT1** Synthetic KYC Directive v1→v2: a renumbered section is detected as `renumbered` (not removed + added), and modified subsections match gold.
- **M7-AT2** A threshold change from 48h → 24h → `tightened`, with a computed delta.
- **M7-AT3** Impact lists the tenant's KYC policy section that covered the old obligation. Another tenant's policies are never considered.
- **M7-AT4** No `RemediationTask` row exists before approval. After approval, tasks exist with `approved_by` set.
- **M7-AT5** The suggested due date computation is unit-tested, including when the effective date is in the past.
- **M7-AT6** `check_sources` refuses non-allow-listed domains and is idempotent for unchanged hashes.
