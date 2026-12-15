# Synthetic regulator corpus: "Central Bank of Examplia"

**Fictional.** Examplia, its central bank, its Act 9001 and every provision here are invented
test data. They are not real law and don't describe any real institution (INV-02, INV-04).

| File | What it exercises |
|---|---|
| `sources/act.md` | An Act: Parts, marginal headings, `12. (1)` on one line, `(a)`–`(i)` then roman `(i)`/`(ii)` under letter `(i)`, quoted definitions (one scoped to a section), internal and external cross-references, a page break mid-section |
| `sources/kyc_v1.md`, `kyc_v2.md` | A KYC Directive in two versions. v2 tightens 4.1 (verify *before*, not within 14 days) and 6.1 (5 → 7 years), inserts section 5 and renumbers record keeping 5 → 6 and sanctions 6 → 7. Decimal clauses `4.2.1`, cross-instrument references |
| `sources/aml_v1.md`, `aml_v2.md` | The Synthetic AML Directive (2024, 2026) that the M1 agent scripts, demo and placeholder obligations cite. v2026 supersedes v2024 and raises record retention from five to six years. Its first definition line wraps mid-sentence below a marginal heading |
| `sources/notice_01.md` | An amending Notice that replaces paragraph 6.2 of v2 from 1 January 2026 (partial amendment) |
| `guideline_draft.html` | A draft Guideline in HTML with `Paragraph N` numbering: drafts are never in force |
| `manifest.yaml` | The corpus manifest, in the same schema as `data/corpus/manifest.yaml`: versions, dates, relations (two file-less circulars test revocation and unknown dates). Aliases are derived from titles |
| `gold/*.json` | Hand-written gold labels: tree (path, label, heading), definitions (term, path, scope) and cross-references (target and resolution) |
| `pdf/*.pdf` | Generated from `sources/` by `uv run python scripts/build_synthetic_corpus.py` (reproducible; a test fails if they are stale) |

Gold labels for the Act, KYC directive, Notice and Guideline were written from the source text
before the extractors existed (slice 1). The AML directive's gold (`aml_v1.json`, `aml_v2.json`)
was added in slice 2b, after the extractors existed. All gold comes from the same author as the
rules, so scores on this corpus show the rules handle these forms; they are
**not** an accuracy measure for real regulations (INV-17).
