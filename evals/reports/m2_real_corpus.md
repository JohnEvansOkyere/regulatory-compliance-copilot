# M2 real-corpus ingestion report

- Generated: 2026-12-15 by `scripts/corpus_report.py`
- Manifest sha256: `e045087c29fde0cc…`; pipeline `m2.2`; OCR engine: tesseract 5.5.0
- In-force status as of 2026-12-15 (`resolve_in_force`)
- Versions with at least one provision: **10** of 12

Counts only, measured from the stored rows. Flagged characters are text outside every provision (front matter, contents tables). Anomalies are marker-like lines kept as text for a human to check. **None of these numbers is an accuracy measure**: the real corpus has no gold labels yet. Every entry is `verified: false` until the owner checks the manifest, so none is treated as in force (ADR-007).

| Version | Outcome | State | Pages (OCR) | OCR quality | Low-quality pages | Provisions | Definitions | Flagged chars | Anomalies | Refs (unresolved) | In force |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `bog-cisd@March 2026` | created | parsed | 124 (2) | 0.0 | 2, 123 | 1344 | 197 | 7921 (3%) | 59 | 54 (5) | needs_review:unverified |
| `bog-cisd@October 2018` | registered_without_file | registered | 0 (0) | - | - | 0 | 0 | 0 | 0 | 0 (0) | needs_review:unverified |
| `bog-fic-aml-agency-banking@September 2025` | created | parsed | 10 (0) | - | - | 57 | 0 | 4019 (29%) | 1 | 4 (1) | needs_review:unverified |
| `bog-fic-aml-cft-guideline-banks-nbfi@July 2018` | created | parsed | 121 (0) | - | - | 712 | 0 | 22022 (10%) | 25 | 11 (5) | needs_review:unverified |
| `bog-fic-aml-forex-bureaux@September 2025` | created | parsed | 40 (0) | - | - | 217 | 0 | 11450 (21%) | 39 | 13 (3) | needs_review:unverified |
| `bog-notice-ghana-card-2022@2022` | created | parsed | 2 (0) | - | - | 2 | 0 | 585 (27%) | 1 | 2 (1) | needs_review:unverified |
| `bog-sgn-ghana-card@June 2022` | registered_without_file | registered | 0 (0) | - | - | 0 | 0 | 0 | 0 | 0 (0) | needs_review:unverified |
| `bog-sgn-ghana-card@November 2025` | created | parsed | 19 (0) | - | - | 163 | 0 | 3947 (13%) | 2 | 0 (0) | needs_review:unverified |
| `dpc-guidelines-demonstrate-compliance@2025` | created | parsed | 7 (0) | - | - | 32 | 0 | 496 (5%) | 16 | 4 (4) | needs_review:unverified |
| `gh-act-1044@2020` | created | parsed | 60 (60) | 0.953 | - | 508 | 62 | 3211 (3%) | 219 | 126 (16) | needs_review:unverified |
| `gh-act-749@2008` | created | parsed | 30 (0) | - | - | 287 | 47 | 2551 (6%) | 25 | 28 (0) | needs_review:unverified |
| `gh-act-930@2016` | created | parsed | 138 (0) | - | - | 1401 | 63 | 8914 (3%) | 50 | 295 (12) | needs_review:unverified |

## Provisions by kind

- `bog-cisd@March 2026` (pypdf-text-layer+tesseract): paragraph 439, part 33, schedule 8, section 171, subparagraph 34, subsection 659
- `bog-fic-aml-agency-banking@September 2025` (pypdf-text-layer): clause 29, schedule 2, section 6, subparagraph 20
- `bog-fic-aml-cft-guideline-banks-nbfi@July 2018` (pypdf-text-layer): clause 90, paragraph 360, schedule 5, section 22, subparagraph 235
- `bog-fic-aml-forex-bureaux@September 2025` (pypdf-text-layer): clause 22, paragraph 21, part 1, schedule 5, section 22, subparagraph 97, subsection 49
- `bog-notice-ghana-card-2022@2022` (pypdf-text-layer): subparagraph 2
- `bog-sgn-ghana-card@November 2025` (pypdf-text-layer): clause 11, paragraph 53, section 23, subparagraph 6, subsection 70
- `dpc-guidelines-demonstrate-compliance@2025` (pypdf-text-layer): paragraph 19, section 11, subparagraph 2
- `gh-act-1044@2020` (pypdf-text-layer+tesseract): paragraph 186, schedule 2, section 64, subparagraph 72, subsection 184
- `gh-act-749@2008` (pypdf-text-layer): paragraph 110, schedule 2, section 51, subparagraph 22, subsection 102
- `gh-act-930@2016` (pypdf-text-layer): paragraph 571, schedule 1, section 160, subparagraph 65, subsection 604

## Notes

- ambiguous alias dropped: Anti-Money Laundering Act: ['gh-act-1044', 'gh-act-749']

Low-quality page threshold: 0.5 (text-layer pages report 1.0 or 0.0; OCR pages report the engine's mean word confidence, which is not an accuracy).
