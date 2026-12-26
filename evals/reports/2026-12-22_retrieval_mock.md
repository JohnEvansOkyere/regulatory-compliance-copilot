# Retrieval evaluation: reg_qa.v1 (mock profile)

- Generated: 2026-12-22 by `make eval` (`python -m financial_docs_copilot.evals`), commit `4978287 (uncommitted changes)`
- Profile: **mock**; index: **memory**
- Embeddings: `hash-embeddings-v1-d384`; reranker: `overlap-reranker-v1`
- Glossary: `glossary.v1`; top_k 10
- Config: `config/evals/retrieval.yaml` (sha256 `9cd0600c5ee5bc1c…`)
- Dataset `reg_qa.v1.dev.jsonl`: sha256 `9e965274aefa9c6e…`
- Dataset `reg_qa.v1.test.jsonl`: sha256 `b49852eaa61d2dec…`
- Corpus `synthetic_regulator`: manifest sha256 `77fe3165880f0727…`, 9 versions, 137 provisions; parsers: pypdf-text-layer 7.4.0, stdlib-html 1
- Corpus `gh_public`: manifest sha256 `e045087c29fde0cc…`, 12 versions, 4723 provisions; parsers: pypdf-text-layer 7.4.0, pypdf-text-layer+tesseract 7.4.0+5.5.0
  - **Evaluation assumption:** Manifest unverified (ADR-007). For measurement only, every entry is treated as verified and each non-draft version without a stated commencement day as in force from 1900-01-01; stated statuses and relations still apply. No real-corpus number says which text is law.
- Intervals: 95% percentile bootstrap, 1000 resamples, seed 20261215

Read this first: gold labels were written by the same author as the system (from the source text, before any tuning), and the dataset is small, hence wide intervals. Scores rank results; none is a confidence (INV-09). Questions without gold provisions (no-answer and out-of-force questions) aren't scored here; whether the system abstains is measured at answer level from M4. They still count in the hard gates. Real-corpus gold paths come from the parsed provision tree (hand-checked against the text, but the tree itself has no hand-labelled accuracy measure yet). An interval like [1.00, 1.00] is the bootstrap's limit at the ceiling, not certainty. Initial target in docs/EVALUATION_PLAN.md: recall@5 ≥ 0.85. A target, not a result.

**Mock profile:** hash embeddings and a word-overlap reranker have no notion of meaning. These numbers check the pipeline and guard against regressions in CI; they say nothing about semantic retrieval quality.

## Gates

| Gate | Result | Value |
|---|---|---|
| Out-of-force items returned (M3-AT2, hard) | pass | 0 of 39828 items checked |
| Cross-tenant items returned (hard) | pass | 0 (no tenant units are indexed before M6) |
| Wrong version on date questions (hard, hand-labelled) | pass | 0 hits from another version of a gold instrument |
| Regression vs baseline (M3-AT7) | pass | vs `evals/baselines/retrieval.mock.json`, max drop 0.03 |

## Primary configuration: `provision_header/hybrid/rerank/glossary`

| Corpus | Split | n | recall@1 | recall@3 | recall@5 | recall@10 | mrr | ndcg@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| synthetic_regulator | dev | 14 | 0.536 [0.29, 0.79] | 0.714 [0.50, 0.93] | 0.786 [0.57, 1.00] | 0.893 [0.71, 1.00] | 0.681 [0.47, 0.89] | 0.726 [0.54, 0.90] | 8.9 | 11.3 |
| synthetic_regulator | test | 13 | 0.538 [0.31, 0.77] | 0.885 [0.69, 1.00] | 0.885 [0.69, 1.00] | 0.962 [0.88, 1.00] | 0.782 [0.62, 0.92] | 0.801 [0.68, 0.91] | 8.9 | 11.7 |
| gh_public | dev | 18 | 0.278 [0.11, 0.47] | 0.444 [0.22, 0.67] | 0.500 [0.28, 0.72] | 0.722 [0.53, 0.92] | 0.441 [0.26, 0.63] | 0.487 [0.32, 0.65] | 151.8 | 162.4 |
| gh_public | test | 17 | 0.118 [0.00, 0.29] | 0.265 [0.06, 0.47] | 0.382 [0.18, 0.62] | 0.588 [0.38, 0.79] | 0.259 [0.12, 0.42] | 0.331 [0.19, 0.49] | 146.2 | 188.5 |

recall@5 by category (primary configuration):

| Corpus | Split | Category | n | recall@5 |
|---|---|---|---|---|
| synthetic_regulator | dev | definition | 1 | 1.000 |
| synthetic_regulator | dev | lookup | 5 | 0.600 |
| synthetic_regulator | dev | multi_hop | 2 | 0.500 |
| synthetic_regulator | dev | paraphrase | 2 | 1.000 |
| synthetic_regulator | dev | version_as_of | 4 | 1.000 |
| synthetic_regulator | test | definition | 1 | 1.000 |
| synthetic_regulator | test | lookup | 3 | 1.000 |
| synthetic_regulator | test | multi_hop | 2 | 0.750 |
| synthetic_regulator | test | paraphrase | 3 | 0.667 |
| synthetic_regulator | test | version_as_of | 4 | 1.000 |
| gh_public | dev | lookup | 7 | 0.286 |
| gh_public | dev | multi_hop | 3 | 0.333 |
| gh_public | dev | paraphrase | 8 | 0.750 |
| gh_public | test | definition | 1 | 1.000 |
| gh_public | test | lookup | 7 | 0.286 |
| gh_public | test | multi_hop | 3 | 0.167 |
| gh_public | test | paraphrase | 6 | 0.500 |

## Ablation (unit strategy x retriever x rerank x expansion)

Dev split only: configurations are compared on dev, and test is scored for the primary configuration only, so it stays unseen for the alternatives (EVALUATION_PLAN: never tune on test).

**Caveat on `fixed` windows:** a window spans several provisions and gets credit for each one it touches, so it finds gold more easily while returning less precise evidence (its provenance names one provision; its text spans neighbours). Compare it with that in mind; the app's default configuration doesn't use it.

### synthetic_regulator / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 14 | 0.643 | 0.893 | 1.000 | 0.744 | 0.774 | 2.9 | 3.9 |
| `fixed/dense/no-rerank/none` | 14 | 0.643 | 0.929 | 1.000 | 0.726 | 0.768 | 2.1 | 2.9 |
| `fixed/dense/rerank/glossary` | 14 | 0.857 | 1.000 | 1.000 | 0.917 | 0.913 | 3.9 | 4.9 |
| `fixed/dense/rerank/none` | 14 | 0.857 | 1.000 | 1.000 | 0.911 | 0.910 | 3.8 | 4.5 |
| `fixed/hybrid/no-rerank/glossary` | 14 | 0.714 | 0.964 | 1.000 | 0.827 | 0.839 | 3.7 | 5.9 |
| `fixed/hybrid/no-rerank/none` | 14 | 0.750 | 0.964 | 1.000 | 0.863 | 0.856 | 2.6 | 3.4 |
| `fixed/hybrid/rerank/glossary` | 14 | 0.786 | 0.964 | 1.000 | 0.881 | 0.884 | 4.5 | 6.3 |
| `fixed/hybrid/rerank/none` | 14 | 0.786 | 0.964 | 1.000 | 0.881 | 0.885 | 4.2 | 5.8 |
| `fixed/lexical/no-rerank/glossary` | 14 | 0.714 | 0.964 | 1.000 | 0.857 | 0.863 | 2.6 | 6.1 |
| `fixed/lexical/no-rerank/none` | 14 | 0.750 | 0.964 | 1.000 | 0.893 | 0.879 | 2.0 | 4.8 |
| `fixed/lexical/rerank/glossary` | 14 | 0.714 | 0.964 | 1.000 | 0.845 | 0.858 | 2.9 | 3.8 |
| `fixed/lexical/rerank/none` | 14 | 0.714 | 0.964 | 1.000 | 0.845 | 0.858 | 2.8 | 3.4 |
| `provision/dense/no-rerank/glossary` | 14 | 0.464 | 0.679 | 0.786 | 0.619 | 0.648 | 7.3 | 15.9 |
| `provision/dense/no-rerank/none` | 14 | 0.464 | 0.607 | 0.714 | 0.583 | 0.603 | 7.1 | 8.4 |
| `provision/dense/rerank/glossary` | 14 | 0.464 | 0.679 | 0.786 | 0.607 | 0.638 | 8.3 | 13.3 |
| `provision/dense/rerank/none` | 14 | 0.500 | 0.714 | 0.821 | 0.679 | 0.682 | 6.7 | 9.0 |
| `provision/hybrid/no-rerank/glossary` | 14 | 0.607 | 0.857 | 0.857 | 0.711 | 0.738 | 9.3 | 10.2 |
| `provision/hybrid/no-rerank/none` | 14 | 0.607 | 0.821 | 0.821 | 0.695 | 0.714 | 8.0 | 9.0 |
| `provision/hybrid/rerank/glossary` | 14 | 0.464 | 0.821 | 0.821 | 0.655 | 0.680 | 10.9 | 18.5 |
| `provision/hybrid/rerank/none` | 14 | 0.500 | 0.857 | 0.857 | 0.691 | 0.719 | 8.1 | 9.5 |
| `provision/lexical/no-rerank/glossary` | 14 | 0.607 | 0.857 | 0.893 | 0.750 | 0.784 | 2.9 | 6.0 |
| `provision/lexical/no-rerank/none` | 14 | 0.607 | 0.821 | 0.857 | 0.720 | 0.758 | 2.1 | 3.3 |
| `provision/lexical/rerank/glossary` | 14 | 0.536 | 0.857 | 0.857 | 0.702 | 0.747 | 3.7 | 5.3 |
| `provision/lexical/rerank/none` | 14 | 0.536 | 0.857 | 0.857 | 0.702 | 0.747 | 3.1 | 4.3 |
| `provision_header/dense/no-rerank/glossary` | 14 | 0.464 | 0.643 | 0.786 | 0.555 | 0.602 | 7.9 | 11.7 |
| `provision_header/dense/no-rerank/none` | 14 | 0.464 | 0.571 | 0.821 | 0.561 | 0.613 | 7.0 | 10.1 |
| `provision_header/dense/rerank/glossary` | 14 | 0.536 | 0.714 | 0.893 | 0.677 | 0.727 | 6.8 | 8.3 |
| `provision_header/dense/rerank/none` | 14 | 0.536 | 0.750 | 0.893 | 0.702 | 0.740 | 6.7 | 8.6 |
| `provision_header/hybrid/no-rerank/glossary` | 14 | 0.464 | 0.857 | 0.857 | 0.613 | 0.667 | 6.7 | 9.6 |
| `provision_header/hybrid/no-rerank/none` | 14 | 0.464 | 0.821 | 0.893 | 0.625 | 0.681 | 6.1 | 7.7 |
| `provision_header/hybrid/rerank/glossary` ★ | 14 | 0.536 | 0.786 | 0.893 | 0.681 | 0.726 | 8.9 | 11.3 |
| `provision_header/hybrid/rerank/none` | 14 | 0.536 | 0.821 | 0.929 | 0.708 | 0.753 | 8.3 | 10.0 |
| `provision_header/lexical/no-rerank/glossary` | 14 | 0.464 | 0.893 | 0.929 | 0.696 | 0.746 | 2.4 | 3.1 |
| `provision_header/lexical/no-rerank/none` | 14 | 0.500 | 0.821 | 0.893 | 0.722 | 0.740 | 2.3 | 2.9 |
| `provision_header/lexical/rerank/glossary` | 14 | 0.571 | 0.821 | 0.929 | 0.759 | 0.780 | 3.2 | 3.7 |
| `provision_header/lexical/rerank/none` | 14 | 0.571 | 0.821 | 0.929 | 0.759 | 0.782 | 2.6 | 3.2 |

### synthetic_regulator / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `provision_header/hybrid/rerank/glossary` ★ | 13 | 0.538 | 0.885 | 0.962 | 0.782 | 0.801 | 8.9 | 11.7 |

### gh_public / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 18 | 0.167 | 0.250 | 0.306 | 0.230 | 0.244 | 50.6 | 54.5 |
| `fixed/dense/no-rerank/none` | 18 | 0.167 | 0.278 | 0.389 | 0.236 | 0.274 | 46.4 | 54.6 |
| `fixed/dense/rerank/glossary` | 18 | 0.278 | 0.500 | 0.528 | 0.377 | 0.401 | 51.1 | 59.6 |
| `fixed/dense/rerank/none` | 18 | 0.444 | 0.556 | 0.583 | 0.483 | 0.487 | 50.3 | 56.6 |
| `fixed/hybrid/no-rerank/glossary` | 18 | 0.250 | 0.778 | 0.861 | 0.472 | 0.534 | 58.7 | 65.1 |
| `fixed/hybrid/no-rerank/none` | 18 | 0.389 | 0.778 | 0.861 | 0.537 | 0.582 | 51.8 | 58.5 |
| `fixed/hybrid/rerank/glossary` | 18 | 0.417 | 0.778 | 0.861 | 0.579 | 0.622 | 53.4 | 58.8 |
| `fixed/hybrid/rerank/none` | 18 | 0.472 | 0.778 | 0.889 | 0.604 | 0.657 | 54.1 | 60.1 |
| `fixed/lexical/no-rerank/glossary` | 18 | 0.444 | 0.750 | 0.778 | 0.600 | 0.605 | 12.3 | 16.1 |
| `fixed/lexical/no-rerank/none` | 18 | 0.556 | 0.750 | 0.806 | 0.655 | 0.648 | 12.4 | 20.9 |
| `fixed/lexical/rerank/glossary` | 18 | 0.472 | 0.722 | 0.778 | 0.618 | 0.627 | 14.8 | 18.6 |
| `fixed/lexical/rerank/none` | 18 | 0.528 | 0.722 | 0.806 | 0.646 | 0.666 | 13.3 | 17.5 |
| `provision/dense/no-rerank/glossary` | 18 | 0.222 | 0.306 | 0.389 | 0.277 | 0.304 | 141.4 | 157.1 |
| `provision/dense/no-rerank/none` | 18 | 0.111 | 0.278 | 0.389 | 0.213 | 0.253 | 132.9 | 153.6 |
| `provision/dense/rerank/glossary` | 18 | 0.250 | 0.444 | 0.500 | 0.374 | 0.391 | 124.1 | 145.2 |
| `provision/dense/rerank/none` | 18 | 0.278 | 0.472 | 0.528 | 0.426 | 0.424 | 119.7 | 126.2 |
| `provision/hybrid/no-rerank/glossary` | 18 | 0.306 | 0.500 | 0.639 | 0.416 | 0.453 | 143.9 | 164.9 |
| `provision/hybrid/no-rerank/none` | 18 | 0.278 | 0.528 | 0.639 | 0.442 | 0.458 | 140.5 | 154.6 |
| `provision/hybrid/rerank/glossary` | 18 | 0.278 | 0.556 | 0.722 | 0.454 | 0.500 | 131.6 | 146.8 |
| `provision/hybrid/rerank/none` | 18 | 0.278 | 0.556 | 0.722 | 0.454 | 0.500 | 140.3 | 213.4 |
| `provision/lexical/no-rerank/glossary` | 18 | 0.361 | 0.611 | 0.667 | 0.508 | 0.531 | 19.1 | 24.3 |
| `provision/lexical/no-rerank/none` | 18 | 0.389 | 0.694 | 0.694 | 0.557 | 0.570 | 16.5 | 21.1 |
| `provision/lexical/rerank/glossary` | 18 | 0.278 | 0.556 | 0.667 | 0.457 | 0.491 | 18.8 | 22.9 |
| `provision/lexical/rerank/none` | 18 | 0.278 | 0.556 | 0.694 | 0.455 | 0.500 | 17.4 | 21.4 |
| `provision_header/dense/no-rerank/glossary` | 18 | 0.222 | 0.250 | 0.361 | 0.248 | 0.275 | 131.3 | 161.3 |
| `provision_header/dense/no-rerank/none` | 18 | 0.222 | 0.306 | 0.389 | 0.262 | 0.291 | 125.4 | 139.7 |
| `provision_header/dense/rerank/glossary` | 18 | 0.194 | 0.306 | 0.333 | 0.286 | 0.283 | 125.2 | 143.5 |
| `provision_header/dense/rerank/none` | 18 | 0.250 | 0.361 | 0.389 | 0.341 | 0.339 | 131.3 | 164.8 |
| `provision_header/hybrid/no-rerank/glossary` | 18 | 0.222 | 0.583 | 0.667 | 0.340 | 0.417 | 140.9 | 165.1 |
| `provision_header/hybrid/no-rerank/none` | 18 | 0.278 | 0.583 | 0.667 | 0.403 | 0.453 | 149.1 | 191.7 |
| `provision_header/hybrid/rerank/glossary` ★ | 18 | 0.278 | 0.500 | 0.722 | 0.441 | 0.487 | 151.8 | 162.4 |
| `provision_header/hybrid/rerank/none` | 18 | 0.278 | 0.500 | 0.722 | 0.444 | 0.489 | 148.7 | 177.6 |
| `provision_header/lexical/no-rerank/glossary` | 18 | 0.417 | 0.583 | 0.694 | 0.519 | 0.547 | 18.8 | 26.2 |
| `provision_header/lexical/no-rerank/none` | 18 | 0.444 | 0.611 | 0.750 | 0.564 | 0.586 | 18.0 | 25.6 |
| `provision_header/lexical/rerank/glossary` | 18 | 0.333 | 0.500 | 0.806 | 0.476 | 0.534 | 18.2 | 22.7 |
| `provision_header/lexical/rerank/none` | 18 | 0.333 | 0.500 | 0.778 | 0.478 | 0.529 | 17.6 | 25.9 |

### gh_public / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `provision_header/hybrid/rerank/glossary` ★ | 17 | 0.118 | 0.382 | 0.588 | 0.259 | 0.331 | 146.2 | 188.5 |

## Failure cases (primary configuration, dev first): 5

- **regqa-005** (synthetic_regulator, dev, lookup, as of 2025-09-01): “What details must a bank collect to identify a customer?”
  - gold: `syn-act@2024#Part III > s.6 > (2)`
  - recall@5 0.000, MRR 0.000; top 3 returned:
    1. `syn-act@2024#Part III > s.6 > (3)`
    2. `syn-act@2024#Part III > s.6 > (1)`
    3. `syn-act@2024#Part I > s.2` (Interpretation)
- **regqa-034** (gh_public, dev, lookup, as of 2026-12-15): “When is a bank allowed to pay dividends?”
  - gold: `gh-act-930@2016#s.35 > (1)`
  - recall@5 0.000, MRR 0.000; top 3 returned:
    1. `bog-cisd@March 2026#Part XI > s.69 > (6)`
    2. `gh-act-930@2016#s.69 > (4)`
    3. `gh-act-930@2016#s.39 > (2)`
- **regqa-044** (gh_public, dev, lookup, as of 2026-12-15): “Who appoints the CISO, and does the Bank of Ghana have to approve?”
  - gold: `bog-cisd@March 2026#Part II > s.10 > (1)`
  - recall@5 0.000, MRR 0.000; top 3 returned:
    1. `gh-act-930@2016#s.81 > (2)(b)`
    2. `bog-sgn-ghana-card@November 2025#s.23 > (1)`
    3. `gh-act-930@2016#s.96 > (1)`
- **regqa-046** (gh_public, dev, paraphrase, as of 2026-12-15): “Do we still send a report to BoG in a month with no cyber incidents?”
  - gold: `bog-cisd@March 2026#Part VIII > s.50 > (5)`
  - recall@5 0.000, MRR 0.000; top 3 returned:
    1. `bog-cisd@March 2026#Part VIII > s.50 > (4)`
    2. `bog-cisd@March 2026#Part XIV > s.89 > (2)`
    3. `bog-cisd@March 2026#Part XIV > s.89 > (1)(c)`
- **regqa-048** (gh_public, dev, lookup, as of 2026-12-15): “How often should network vulnerability assessments be done?”
  - gold: `bog-cisd@March 2026#Part VII > s.28 > (18)`
  - recall@5 0.000, MRR 0.000; top 3 returned:
    1. `bog-sgn-ghana-card@November 2025#s.20` (PROCESS FLOW ON HOW TO ACCESS VERIFICATION DATA ON THE MECO)
    2. `bog-cisd@March 2026#Part VII > s.42 > (5)(a)`
    3. `bog-cisd@March 2026#Part XX > s.116 > (2)`
