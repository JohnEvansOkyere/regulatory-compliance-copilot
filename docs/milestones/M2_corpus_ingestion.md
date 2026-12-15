# M2 — Regulatory corpus ingestion

**Status:** not started · **Depends on:** M1 · **Implements:** FR-01 · AC-02, AC-03

## Goal
Turn regulatory instruments into a versioned, time-aware **provision tree** with definitions and
cross-references, plus deterministic as-of resolution. Deliver both the synthetic regulator corpus (for CI) and the first real public corpus pack.

## In scope
- **Synthetic regulator corpus** `tests/fixtures/synthetic_regulator/`: a fictional "Central Bank of Examplia" with:
  - an Act (parts, sections, subsections, and definitions)
  - a KYC Directive in v1 and v2 (v2 tightens two obligations and renumbers one section)
  - an amending Notice that changes one subsection
  - a draft Guideline
  - nested cross-references

  Each comes with gold labels (tree, definitions, cross-refs). Generated from Markdown → PDF by script.
- **Corpus manifest** `data/corpus/manifest.yaml` (schema-validated): one entry per instrument version with issuer, type, title, reference, version, status, dates, relations, `source_url`, `allowed_domain`, expected `sha256` (optional until first fetch), and `reuse_terms`. **Start with 5–10 real Ghanaian instruments chosen by the project owner. Every field comes from the official source, never generated.**
- `scripts/fetch_corpus.py`: downloads only from allow-listed domains, verifies or pins hashes, stores to immutable storage, and is rate-limited and polite.
- **Parsing:** a `DocumentParser` port, with a PDF text-layer adapter and an HTML adapter (Docling optional per ADR). A **provision segmenter** detects numbering patterns (`PART II`, `12.`, `(3)`, `(b)`, `4.2.1`, `Paragraph 7`), builds the tree, and normalises paths. Unrecognised spans are flagged.
- **Definitions and cross-references:** extractors (regex/grammar first, with an LLM fallback behind the port), resolving references to provision IDs within and across instruments.
- **Domain:** `versioning.resolve_in_force(instrument_ids, as_of)` honours status, effective dates, supersedes/amends/revokes relations, and partial amendments.
- **Persistence:** Alembic `0003` (`0002` was used by the M1 close-out): knowledge-plane tables from `docs/DATA_MODEL.md`.
- **API:** `POST /corpus/sync` (admin, idempotent), `GET /instruments`, `GET /instruments/{id}/versions`, `GET /provisions/{id}`.
- **Tools made real:** `get_provision`, `get_ancestors`, `get_definition`, `follow_cross_reference`.

## Findings from the real corpus (2026-12-14, see `data/corpus/manifest.yaml`)
- **OCR is required, not optional:** Act 1044 (the core AML Act) is an image-only scan, and the 2026 cyber directive has image-only front pages. M2 must include a Tesseract (or equivalent) fallback behind `DocumentParser`, with page-level `text_layer` and quality recorded.
- **Dates are often imprecise:** "comes into effect from the date of issue" with only a month on the cover. `resolve_in_force` must handle `effective_from: null` + `effective_from_text`, and route these to human review rather than guess a day.
- **Supersession is often partial or indirect:** the Nov 2025 Ghana Card SGN replaces the *June 2022 SGN*, not the Jan 2022 notice. Relations come only from document text, with evidence recorded.
- **Unverified entries** (`verified: false`) are ingested as `needs_review` and never treated as in force.

## Acceptance tests
- **M2-AT1** The synthetic Act parses to a tree that matches the gold tree (paths, labels, headings). Every character of body text belongs to exactly one provision, or is flagged.
- **M2-AT2** Definitions and cross-references match gold with F1 ≥ the threshold you record, and unresolved references are listed.
- **M2-AT3** Page numbers and char offsets slice back to the exact provision text.
- **M2-AT4** `resolve_in_force` table tests: before v2 → v1; after → v2; the amended subsection shows the Notice's text after its effective date; drafts are never in force; revoked instruments are excluded.
- **M2-AT5** Re-syncing the same manifest is a no-op (hashes). A changed file creates a new version, never an overwrite.
- **M2-AT6** The fetcher refuses non-allow-listed domains and hash mismatches.
- **M2-AT7** At least 5 real instruments ingest. The ingestion report lists provision counts, flagged spans, and unresolved references per instrument.
- **M2-AT8** Act 1044 (image-only) is ingested through the OCR path, with per-page quality recorded. A version with `effective_from: null` is reported as `needs_review` by `resolve_in_force`, never silently in force.

## Pitfalls
Don't chunk in this milestone. Retrieval units come in M3. Don't use an LLM to decide effective dates (INV-06). Don't let the coding agent "fill in" manifest metadata (INV-04).
