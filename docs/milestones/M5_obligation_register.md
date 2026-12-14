# M5 — Obligation register

**Status:** not started · **Depends on:** M3 (can run in parallel with M4) · **Implements:** FR-05 · AC-09 · ADR-005

## Goal
Extract atomic, cited obligations from in-force provisions into a register that humans verify. It's the analytical
backbone for gap and change analysis, and the asset clients value most.

## In scope
- `services/obligations`: per provision, an LLM structured extraction (`prompts/obligations/extract.v1.md`) of actor, modality, action, object, conditions, deadline text, thresholds, topic tags, and a quote span.
- **Deterministic post-processing:**
  - The quote must be a substring of the provision, and its offsets are stored.
  - Modality must be consistent with trigger words (shall, must, shall not, may, should).
  - Thresholds and deadlines are normalised to numbers and units by parsers ("GH₵ 5,000", "within 24 hours", "not later than 30 days").
  - Duplicates within a provision are removed.
- **Lineage:** match obligations across versions (same provision lineage + similarity + structured-field comparison) to assign `lineage_id`.
- **Graph:** the `extract-obligations` run ends in the `review_obligations` interrupt. Reviewers accept, edit, or reject in bulk, and a reason is required for edits and rejections.
- **API:** `GET /obligations` (filters) and `POST /instrument-versions/{id}/extract-obligations`. Make `list_obligations` and `get_obligation` real.
- **Evals:** the `obligations.v1` gold set, with P/R/F1 and per-field accuracy. Compare extraction with and without contextual ancestors.

## Acceptance tests
- **M5-AT1** Synthetic Directive v1 → extracted obligations match gold with F1 recorded in the report (not asserted against a target yet).
- **M5-AT2** "within 24 hours" → `{value: 24, unit: "hours"}`. "GH₵ 5,000" → `{amount: 5000, currency: "GHS"}`.
- **M5-AT3** Verification records the verifier, timestamp, and reason. Edits create a new row version, and the original is retained.
- **M5-AT4** A scripted LLM returning a quote not in the provision → the obligation is rejected automatically as `needs_human_review` (it isn't stored as suggested).
- **M5-AT5** v1→v2 lineage: unchanged obligations share a `lineage_id`, and new ones get a new ID (matches gold).
- **M5-AT6** Only `verified` obligations are counted in formal gap stats. Suggested ones are flagged where they're shown.
