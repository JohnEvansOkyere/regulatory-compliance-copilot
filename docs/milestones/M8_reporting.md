# M8 — Reporting Agent

**Status:** not started · **Depends on:** M7 · **Implements:** FR-08 · AC-12

## Goal
Produce professional, traceable gap and change reports from **approved** state only, publishable after human approval.

## In scope
- Report schema and templates:
  - Executive summary
  - Scope and as-of date
  - Methodology and limitations
  - Coverage statistics
  - Top gaps by suggested risk
  - Change summary
  - Remediation plan
  - Evidence appendix with every citation
  - Reviewer sign-offs
- **Reporting Agent** (workflow): fills the structure deterministically from approved findings and changes. An LLM writes only the narrative sections, where every sentence must carry `[F-123]`/`[P-456]` references that are validated against state.
- A **decision-language guard** (deterministic + tested phrase list): blocks "compliant", "non-compliant", "meets all requirements", "certified", and similar, then regenerates or flags.
- `approve_publication` interrupt → the report is frozen and versioned. Export to Markdown, DOCX, and PDF (library per ADR), with a disclaimer footer.
- **Evals:** sentence traceability (must be 100%), guard violations (= 0), and a human-readability spot check.

## Acceptance tests
- **M8-AT1** A report built from fixture state contains only accepted or edited findings. Rejected findings never appear.
- **M8-AT2** A narrative sentence without a valid reference → rejected and regenerated, or the section is flagged.
- **M8-AT3** A mock LLM emitting "the institution is fully compliant" → the guard blocks it (hard gate).
- **M8-AT4** Export is impossible before publication (409). Published reports are immutable, and regenerating one creates a new version.
- **M8-AT5** Every citation in the appendix resolves to a provision and quote that pass the verifier.
