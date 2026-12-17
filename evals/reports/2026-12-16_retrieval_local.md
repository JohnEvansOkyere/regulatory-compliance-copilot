# Retrieval evaluation: reg_qa.v1 (local profile)

- Generated: 2026-12-16 by `make eval` (`python -m financial_docs_copilot.evals`), commit `9eb3f9b`
- Profile: **local**; index: **postgres**
- Embeddings: `BAAI/bge-small-en-v1.5 (sentence-transformers 6.3.0)`; reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2 (sentence-transformers 6.3.0)`
- Glossary: `glossary.v1`; top_k 10
- Config: `config/evals/retrieval.yaml` (sha256 `9cd0600c5ee5bc1c…`)
- Dataset `reg_qa.v1.dev.jsonl`: sha256 `9e965274aefa9c6e…`
- Dataset `reg_qa.v1.test.jsonl`: sha256 `b49852eaa61d2dec…`
- Corpus `synthetic_regulator`: manifest sha256 `77fe3165880f0727…`, 9 versions, 137 provisions; parsers: pypdf-text-layer 7.4.0, stdlib-html 1
- Corpus `gh_public`: manifest sha256 `e045087c29fde0cc…`, 12 versions, 4723 provisions; parsers: pypdf-text-layer 7.4.0, pypdf-text-layer+tesseract 7.4.0+5.5.0
  - **Evaluation assumption:** Manifest unverified (ADR-007). For measurement only, every entry is treated as verified and each non-draft version without a stated commencement day as in force from 1900-01-01; stated statuses and relations still apply. No real-corpus number says which text is law.
- Intervals: 95% percentile bootstrap, 1000 resamples, seed 20261215

Read this first: gold labels were written by the same author as the system (from the source text, before any tuning), and the dataset is small, hence wide intervals. Scores rank results; none is a confidence (INV-09). Questions without gold provisions (no-answer and out-of-force questions) aren't scored here; whether the system abstains is measured at answer level from M4. They still count in the hard gates. Real-corpus gold paths come from the parsed provision tree (hand-checked against the text, but the tree itself has no hand-labelled accuracy measure yet). An interval like [1.00, 1.00] is the bootstrap's limit at the ceiling, not certainty. Initial target in docs/EVALUATION_PLAN.md: recall@5 ≥ 0.85. A target, not a result.

## Gates

| Gate | Result | Value |
|---|---|---|
| Out-of-force items returned (M3-AT2, hard) | pass | 0 of 38939 items checked |
| Cross-tenant items returned (hard) | pass | 0 (no tenant units are indexed before M6) |
| Wrong version on date questions (hard, hand-labelled) | pass | 0 hits from another version of a gold instrument |
| Regression vs baseline (M3-AT7) | pass | no baseline |
- Note: baseline rewritten by this run (--update-baseline)

## Primary configuration: `provision_header/hybrid/rerank/glossary`

| Corpus | Split | n | recall@1 | recall@3 | recall@5 | recall@10 | mrr | ndcg@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| synthetic_regulator | dev | 14 | 0.786 [0.57, 0.96] | 0.857 [0.64, 1.00] | 0.929 [0.79, 1.00] | 1.000 [1.00, 1.00] | 0.879 [0.70, 1.00] | 0.906 [0.76, 1.00] | 294.8 | 362.5 |
| synthetic_regulator | test | 13 | 0.769 [0.58, 0.96] | 1.000 [1.00, 1.00] | 1.000 [1.00, 1.00] | 1.000 [1.00, 1.00] | 0.923 [0.81, 1.00] | 0.931 [0.85, 0.99] | 333.1 | 449.1 |
| gh_public | dev | 18 | 0.500 [0.28, 0.72] | 0.667 [0.47, 0.83] | 0.750 [0.56, 0.92] | 0.806 [0.61, 0.94] | 0.670 [0.47, 0.85] | 0.672 [0.51, 0.83] | 1287.9 | 1488.5 |
| gh_public | test | 17 | 0.471 [0.26, 0.68] | 0.647 [0.41, 0.88] | 0.765 [0.59, 0.94] | 0.853 [0.68, 1.00] | 0.614 [0.41, 0.81] | 0.671 [0.48, 0.83] | 1127.0 | 1476.2 |

recall@5 by category (primary configuration):

| Corpus | Split | Category | n | recall@5 |
|---|---|---|---|---|
| synthetic_regulator | dev | definition | 1 | 1.000 |
| synthetic_regulator | dev | lookup | 5 | 0.800 |
| synthetic_regulator | dev | multi_hop | 2 | 1.000 |
| synthetic_regulator | dev | paraphrase | 2 | 1.000 |
| synthetic_regulator | dev | version_as_of | 4 | 1.000 |
| synthetic_regulator | test | definition | 1 | 1.000 |
| synthetic_regulator | test | lookup | 3 | 1.000 |
| synthetic_regulator | test | multi_hop | 2 | 1.000 |
| synthetic_regulator | test | paraphrase | 3 | 1.000 |
| synthetic_regulator | test | version_as_of | 4 | 1.000 |
| gh_public | dev | lookup | 7 | 0.857 |
| gh_public | dev | multi_hop | 3 | 0.667 |
| gh_public | dev | paraphrase | 8 | 0.688 |
| gh_public | test | definition | 1 | 1.000 |
| gh_public | test | lookup | 7 | 0.857 |
| gh_public | test | multi_hop | 3 | 0.667 |
| gh_public | test | paraphrase | 6 | 0.667 |

## Ablation (unit strategy x retriever x rerank x expansion)

Dev split only: configurations are compared on dev, and test is scored for the primary configuration only, so it stays unseen for the alternatives (EVALUATION_PLAN: never tune on test).

**Caveat on `fixed` windows:** a window spans several provisions and gets credit for each one it touches, so it finds gold more easily while returning less precise evidence (its provenance names one provision; its text spans neighbours). Compare it with that in mind; the app's default configuration doesn't use it.

### synthetic_regulator / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 14 | 0.643 | 0.893 | 1.000 | 0.741 | 0.779 | 27.6 | 31.6 |
| `fixed/dense/no-rerank/none` | 14 | 0.679 | 0.893 | 1.000 | 0.798 | 0.807 | 31.4 | 36.5 |
| `fixed/dense/rerank/glossary` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 320.0 | 361.3 |
| `fixed/dense/rerank/none` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 334.2 | 482.4 |
| `fixed/hybrid/no-rerank/glossary` | 14 | 0.643 | 0.964 | 1.000 | 0.758 | 0.793 | 27.8 | 29.7 |
| `fixed/hybrid/no-rerank/none` | 14 | 0.643 | 0.964 | 1.000 | 0.770 | 0.804 | 28.8 | 34.6 |
| `fixed/hybrid/rerank/glossary` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 325.4 | 571.2 |
| `fixed/hybrid/rerank/none` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 311.0 | 391.1 |
| `fixed/lexical/no-rerank/glossary` | 14 | 0.643 | 0.893 | 1.000 | 0.780 | 0.808 | 4.6 | 6.2 |
| `fixed/lexical/no-rerank/none` | 14 | 0.643 | 0.893 | 1.000 | 0.776 | 0.807 | 4.9 | 8.0 |
| `fixed/lexical/rerank/glossary` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 401.4 | 501.2 |
| `fixed/lexical/rerank/none` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 246.9 | 431.3 |
| `provision/dense/no-rerank/glossary` | 14 | 0.536 | 0.821 | 0.929 | 0.708 | 0.759 | 21.7 | 22.9 |
| `provision/dense/no-rerank/none` | 14 | 0.536 | 0.750 | 0.929 | 0.681 | 0.741 | 24.0 | 33.0 |
| `provision/dense/rerank/glossary` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 204.0 | 294.0 |
| `provision/dense/rerank/none` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 196.4 | 278.7 |
| `provision/hybrid/no-rerank/glossary` | 14 | 0.607 | 0.821 | 0.929 | 0.730 | 0.778 | 29.3 | 33.1 |
| `provision/hybrid/no-rerank/none` | 14 | 0.607 | 0.750 | 0.929 | 0.720 | 0.767 | 27.7 | 35.9 |
| `provision/hybrid/rerank/glossary` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 226.5 | 284.6 |
| `provision/hybrid/rerank/none` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 226.3 | 304.3 |
| `provision/lexical/no-rerank/glossary` | 14 | 0.357 | 0.750 | 0.929 | 0.554 | 0.646 | 6.8 | 8.4 |
| `provision/lexical/no-rerank/none` | 14 | 0.357 | 0.750 | 0.857 | 0.542 | 0.626 | 8.4 | 9.9 |
| `provision/lexical/rerank/glossary` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 205.1 | 267.8 |
| `provision/lexical/rerank/none` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 207.1 | 229.0 |
| `provision_header/dense/no-rerank/glossary` | 14 | 0.714 | 0.893 | 1.000 | 0.848 | 0.863 | 25.0 | 29.2 |
| `provision_header/dense/no-rerank/none` | 14 | 0.714 | 0.857 | 1.000 | 0.838 | 0.869 | 24.0 | 28.5 |
| `provision_header/dense/rerank/glossary` | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 248.9 | 323.4 |
| `provision_header/dense/rerank/none` | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 224.0 | 277.7 |
| `provision_header/hybrid/no-rerank/glossary` | 14 | 0.643 | 0.821 | 0.929 | 0.798 | 0.809 | 30.2 | 33.2 |
| `provision_header/hybrid/no-rerank/none` | 14 | 0.643 | 0.857 | 0.929 | 0.794 | 0.817 | 34.7 | 40.3 |
| `provision_header/hybrid/rerank/glossary` ★ | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 294.8 | 362.5 |
| `provision_header/hybrid/rerank/none` | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 290.4 | 412.3 |
| `provision_header/lexical/no-rerank/glossary` | 14 | 0.321 | 0.714 | 0.929 | 0.536 | 0.616 | 6.1 | 7.4 |
| `provision_header/lexical/no-rerank/none` | 14 | 0.321 | 0.750 | 0.857 | 0.526 | 0.599 | 8.1 | 10.6 |
| `provision_header/lexical/rerank/glossary` | 14 | 0.786 | 0.857 | 0.929 | 0.865 | 0.879 | 257.1 | 387.4 |
| `provision_header/lexical/rerank/none` | 14 | 0.786 | 0.857 | 0.929 | 0.865 | 0.879 | 257.8 | 399.0 |

### synthetic_regulator / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `provision_header/hybrid/rerank/glossary` ★ | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.931 | 333.1 | 449.1 |

### gh_public / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 18 | 0.472 | 0.778 | 0.806 | 0.603 | 0.605 | 40.4 | 46.8 |
| `fixed/dense/no-rerank/none` | 18 | 0.472 | 0.778 | 0.806 | 0.622 | 0.621 | 38.1 | 45.8 |
| `fixed/dense/rerank/glossary` | 18 | 0.556 | 0.778 | 0.861 | 0.677 | 0.677 | 555.8 | 693.0 |
| `fixed/dense/rerank/none` | 18 | 0.556 | 0.778 | 0.861 | 0.678 | 0.678 | 535.0 | 862.5 |
| `fixed/hybrid/no-rerank/glossary` | 18 | 0.361 | 0.667 | 0.861 | 0.542 | 0.573 | 47.5 | 61.5 |
| `fixed/hybrid/no-rerank/none` | 18 | 0.361 | 0.667 | 0.833 | 0.545 | 0.572 | 49.2 | 55.9 |
| `fixed/hybrid/rerank/glossary` | 18 | 0.556 | 0.750 | 0.889 | 0.650 | 0.668 | 531.4 | 739.2 |
| `fixed/hybrid/rerank/none` | 18 | 0.556 | 0.806 | 0.944 | 0.675 | 0.700 | 557.0 | 766.2 |
| `fixed/lexical/no-rerank/glossary` | 18 | 0.250 | 0.472 | 0.583 | 0.379 | 0.384 | 27.0 | 37.3 |
| `fixed/lexical/no-rerank/none` | 18 | 0.250 | 0.417 | 0.583 | 0.367 | 0.370 | 27.6 | 40.4 |
| `fixed/lexical/rerank/glossary` | 18 | 0.444 | 0.611 | 0.722 | 0.546 | 0.553 | 538.9 | 814.6 |
| `fixed/lexical/rerank/none` | 18 | 0.472 | 0.611 | 0.722 | 0.574 | 0.570 | 658.1 | 950.2 |
| `provision/dense/no-rerank/glossary` | 18 | 0.361 | 0.667 | 0.806 | 0.543 | 0.589 | 40.7 | 43.1 |
| `provision/dense/no-rerank/none` | 18 | 0.389 | 0.667 | 0.833 | 0.595 | 0.623 | 46.6 | 57.4 |
| `provision/dense/rerank/glossary` | 18 | 0.528 | 0.861 | 0.861 | 0.732 | 0.745 | 873.8 | 1257.0 |
| `provision/dense/rerank/none` | 18 | 0.528 | 0.917 | 0.917 | 0.743 | 0.767 | 838.5 | 1246.6 |
| `provision/hybrid/no-rerank/glossary` | 18 | 0.250 | 0.389 | 0.750 | 0.391 | 0.462 | 53.6 | 66.4 |
| `provision/hybrid/no-rerank/none` | 18 | 0.194 | 0.472 | 0.833 | 0.392 | 0.481 | 55.3 | 66.3 |
| `provision/hybrid/rerank/glossary` | 18 | 0.528 | 0.833 | 0.833 | 0.732 | 0.728 | 1292.8 | 1400.1 |
| `provision/hybrid/rerank/none` | 18 | 0.528 | 0.889 | 0.889 | 0.745 | 0.752 | 1324.7 | 1460.3 |
| `provision/lexical/no-rerank/glossary` | 18 | 0.056 | 0.139 | 0.306 | 0.137 | 0.167 | 28.4 | 39.0 |
| `provision/lexical/no-rerank/none` | 18 | 0.056 | 0.139 | 0.250 | 0.131 | 0.151 | 29.6 | 38.6 |
| `provision/lexical/rerank/glossary` | 18 | 0.278 | 0.417 | 0.417 | 0.380 | 0.374 | 1331.3 | 1398.7 |
| `provision/lexical/rerank/none` | 18 | 0.278 | 0.417 | 0.417 | 0.380 | 0.374 | 1403.7 | 1640.0 |
| `provision_header/dense/no-rerank/glossary` | 18 | 0.361 | 0.722 | 0.806 | 0.542 | 0.587 | 39.3 | 44.4 |
| `provision_header/dense/no-rerank/none` | 18 | 0.417 | 0.722 | 0.750 | 0.581 | 0.601 | 41.9 | 55.9 |
| `provision_header/dense/rerank/glossary` | 18 | 0.528 | 0.778 | 0.833 | 0.668 | 0.692 | 827.6 | 1048.4 |
| `provision_header/dense/rerank/none` | 18 | 0.528 | 0.778 | 0.778 | 0.662 | 0.675 | 683.2 | 1028.2 |
| `provision_header/hybrid/no-rerank/glossary` | 18 | 0.306 | 0.500 | 0.806 | 0.457 | 0.522 | 59.4 | 88.0 |
| `provision_header/hybrid/no-rerank/none` | 18 | 0.361 | 0.639 | 0.833 | 0.521 | 0.582 | 56.4 | 72.7 |
| `provision_header/hybrid/rerank/glossary` ★ | 18 | 0.500 | 0.750 | 0.806 | 0.670 | 0.672 | 1287.9 | 1488.5 |
| `provision_header/hybrid/rerank/none` | 18 | 0.500 | 0.833 | 0.833 | 0.676 | 0.699 | 1293.1 | 1435.3 |
| `provision_header/lexical/no-rerank/glossary` | 18 | 0.139 | 0.139 | 0.361 | 0.195 | 0.219 | 30.0 | 49.8 |
| `provision_header/lexical/no-rerank/none` | 18 | 0.139 | 0.194 | 0.361 | 0.201 | 0.224 | 31.3 | 45.3 |
| `provision_header/lexical/rerank/glossary` | 18 | 0.389 | 0.528 | 0.528 | 0.477 | 0.479 | 1371.8 | 1533.5 |
| `provision_header/lexical/rerank/none` | 18 | 0.389 | 0.528 | 0.528 | 0.477 | 0.479 | 1329.5 | 1432.9 |

### gh_public / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `provision_header/hybrid/rerank/glossary` ★ | 17 | 0.471 | 0.765 | 0.853 | 0.614 | 0.671 | 1127.0 | 1476.2 |

## Failure cases (primary configuration, dev first): 5

- **regqa-044** (gh_public, dev, lookup, as of 2026-12-15): “Who appoints the CISO, and does the Bank of Ghana have to approve?”
  - gold: `bog-cisd@March 2026#Part II > s.10 > (1)`
  - recall@5 0.000, MRR 0.000; top 3 returned:
    1. `gh-act-930@2016#s.60 > (3)`
    2. `gh-act-930@2016#s.60 > (1)`
    3. `gh-act-930@2016#s.60 > (5)`
- **regqa-046** (gh_public, dev, paraphrase, as of 2026-12-15): “Do we still send a report to BoG in a month with no cyber incidents?”
  - gold: `bog-cisd@March 2026#Part VIII > s.50 > (5)`
  - recall@5 0.000, MRR 0.000; top 3 returned:
    1. `bog-cisd@March 2026#Part VIII > s.50 > (4)`
    2. `bog-cisd@March 2026#Part VIII > s.50 > (3)`
    3. `bog-cisd@March 2026#Part VIII > s.50 > (6)`
- **regqa-009** (synthetic_regulator, dev, lookup, as of 2025-09-01): “What does EDD involve for a high-risk customer?”
  - gold: `syn-kyc@2025#s.4 > 4.3`
  - recall@5 0.000, MRR 0.111; top 3 returned:
    1. `syn-kyc@2025#s.2 > 2.2`
    2. `syn-kyc@2025#s.5 > 5.2`
    3. `syn-kyc@2025#s.4 > 4.2 > 4.2.2`
- **regqa-038** (gh_public, dev, paraphrase, as of 2026-12-15): “How fast must we file an STR with the FIC?”
  - gold: `gh-act-1044@2020#s.38 > (2)`
  - recall@5 0.000, MRR 0.143; top 3 returned:
    1. `bog-fic-aml-forex-bureaux@September 2025#Part C > s.3 > 3.9 > (4)`
    2. `bog-fic-aml-forex-bureaux@September 2025#Part C > s.3 > 3.3 > (1)`
    3. `bog-fic-aml-forex-bureaux@September 2025#Part C > s.3 > 3.6 > (3)`
- **regqa-064** (gh_public, dev, multi_hop, as of 2026-12-15): “Do a bank's agents have to identify customers with the Ghana Card?”
  - gold: `bog-fic-aml-agency-banking@September 2025#s.5 > 5.2 > 5.2.2 > (iii)`, `bog-sgn-ghana-card@November 2025#s.2 > (1)`
  - recall@5 0.500, MRR 0.333; top 3 returned:
    1. `bog-notice-ghana-card-2022@2022#(i)`
    2. `bog-sgn-ghana-card@November 2025#s.2 > (2)`
    3. `bog-sgn-ghana-card@November 2025#s.2 > (1)`
