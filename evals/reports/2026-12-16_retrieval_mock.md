# Retrieval evaluation: reg_qa.v1 (mock profile)

- Generated: 2026-12-16 by `make eval` (`python -m financial_docs_copilot.evals`), commit `d29b612 (uncommitted changes)`
- Profile: **mock**; index: **memory**
- Embeddings: `hash-embeddings-v1-d384`; reranker: `overlap-reranker-v1`
- Glossary: `glossary.v1`; top_k 10
- Config: `config/evals/retrieval.yaml` (sha256 `e84d46dbcb137f6e…`)
- Dataset `reg_qa.v1.dev.jsonl`: sha256 `9e965274aefa9c6e…`
- Dataset `reg_qa.v1.test.jsonl`: sha256 `b49852eaa61d2dec…`
- Corpus `synthetic_regulator`: manifest sha256 `77fe3165880f0727…`, 9 versions, 137 provisions; parsers: pypdf-text-layer 7.4.0, stdlib-html 1
- Corpus `gh_public`: manifest sha256 `e045087c29fde0cc…`, 12 versions, 4723 provisions; parsers: pypdf-text-layer 7.4.0, pypdf-text-layer+tesseract 7.4.0+5.5.0
  - **Evaluation assumption:** Manifest unverified (ADR-007). For measurement only, every entry is treated as verified and each non-draft version without a stated commencement day as in force from 1900-01-01; stated statuses and relations still apply. No real-corpus number says which text is law.
- Intervals: 95% percentile bootstrap, 1000 resamples, seed 20261215

Read this first: gold labels were written by the same author as the system (from the source text, before any tuning), and the dataset is small, hence wide intervals. Scores rank results; none is a confidence (INV-09). Questions without gold provisions (no-answer and out-of-force questions) aren't scored here; whether the system abstains is measured at answer level from M4. They still count in the hard gates. Initial target in docs/EVALUATION_PLAN.md: recall@5 ≥ 0.85. A target, not a result.

**Mock profile:** hash embeddings and a word-overlap reranker have no notion of meaning. These numbers check the pipeline and guard against regressions in CI; they say nothing about semantic retrieval quality.

## Gates

| Gate | Result | Value |
|---|---|---|
| Out-of-force items returned (M3-AT2, hard) | pass | 0 of 39828 items checked |
| Cross-tenant items returned (hard) | pass | 0 (no tenant units are indexed before M6) |
| Regression vs baseline (M3-AT7) | pass | vs `evals/baselines/retrieval.mock.json`, max drop 0.03 |

## Primary configuration: `provision_header/hybrid/rerank/glossary`

| Corpus | Split | n | recall@1 | recall@3 | recall@5 | recall@10 | mrr | ndcg@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| synthetic_regulator | dev | 14 | 0.536 [0.29, 0.79] | 0.714 [0.50, 0.93] | 0.786 [0.57, 1.00] | 0.893 [0.71, 1.00] | 0.681 [0.47, 0.89] | 0.726 [0.54, 0.90] | 3.2 | 3.4 |
| synthetic_regulator | test | 13 | 0.538 [0.31, 0.77] | 0.885 [0.69, 1.00] | 0.885 [0.69, 1.00] | 0.962 [0.88, 1.00] | 0.782 [0.62, 0.92] | 0.801 [0.68, 0.91] | 3.0 | 3.3 |
| gh_public | dev | 18 | 0.278 [0.11, 0.47] | 0.444 [0.22, 0.67] | 0.500 [0.28, 0.72] | 0.722 [0.53, 0.92] | 0.441 [0.26, 0.63] | 0.487 [0.32, 0.65] | 107.6 | 117.5 |
| gh_public | test | 17 | 0.118 [0.00, 0.29] | 0.265 [0.06, 0.47] | 0.382 [0.18, 0.62] | 0.588 [0.38, 0.79] | 0.259 [0.12, 0.42] | 0.331 [0.19, 0.49] | 109.7 | 114.9 |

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

Choose configurations on **dev**; test is shown so the final choice can be checked once, never to tune (EVALUATION_PLAN).

### synthetic_regulator / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 14 | 0.643 | 0.893 | 1.000 | 0.744 | 0.774 | 1.0 | 1.3 |
| `fixed/dense/no-rerank/none` | 14 | 0.643 | 0.929 | 1.000 | 0.726 | 0.768 | 1.0 | 1.2 |
| `fixed/dense/rerank/glossary` | 14 | 0.857 | 1.000 | 1.000 | 0.917 | 0.913 | 1.4 | 1.6 |
| `fixed/dense/rerank/none` | 14 | 0.857 | 1.000 | 1.000 | 0.911 | 0.910 | 1.2 | 1.4 |
| `fixed/hybrid/no-rerank/glossary` | 14 | 0.714 | 0.964 | 1.000 | 0.827 | 0.839 | 1.2 | 1.4 |
| `fixed/hybrid/no-rerank/none` | 14 | 0.750 | 0.964 | 1.000 | 0.863 | 0.856 | 1.0 | 1.2 |
| `fixed/hybrid/rerank/glossary` | 14 | 0.786 | 0.964 | 1.000 | 0.881 | 0.884 | 1.4 | 1.7 |
| `fixed/hybrid/rerank/none` | 14 | 0.786 | 0.964 | 1.000 | 0.881 | 0.885 | 1.3 | 1.5 |
| `fixed/lexical/no-rerank/glossary` | 14 | 0.714 | 0.964 | 1.000 | 0.857 | 0.863 | 0.9 | 1.6 |
| `fixed/lexical/no-rerank/none` | 14 | 0.750 | 0.964 | 1.000 | 0.893 | 0.879 | 0.9 | 1.3 |
| `fixed/lexical/rerank/glossary` | 14 | 0.714 | 0.964 | 1.000 | 0.845 | 0.858 | 1.1 | 1.3 |
| `fixed/lexical/rerank/none` | 14 | 0.714 | 0.964 | 1.000 | 0.845 | 0.858 | 0.9 | 1.2 |
| `provision/dense/no-rerank/glossary` | 14 | 0.464 | 0.679 | 0.786 | 0.619 | 0.648 | 2.6 | 3.0 |
| `provision/dense/no-rerank/none` | 14 | 0.464 | 0.607 | 0.714 | 0.583 | 0.603 | 2.4 | 2.7 |
| `provision/dense/rerank/glossary` | 14 | 0.464 | 0.679 | 0.786 | 0.607 | 0.638 | 2.8 | 3.1 |
| `provision/dense/rerank/none` | 14 | 0.500 | 0.714 | 0.821 | 0.679 | 0.682 | 2.7 | 2.8 |
| `provision/hybrid/no-rerank/glossary` | 14 | 0.607 | 0.857 | 0.857 | 0.711 | 0.738 | 2.7 | 3.0 |
| `provision/hybrid/no-rerank/none` | 14 | 0.607 | 0.821 | 0.821 | 0.695 | 0.714 | 2.7 | 3.1 |
| `provision/hybrid/rerank/glossary` | 14 | 0.464 | 0.821 | 0.821 | 0.655 | 0.680 | 2.8 | 3.1 |
| `provision/hybrid/rerank/none` | 14 | 0.500 | 0.857 | 0.857 | 0.691 | 0.719 | 2.8 | 3.1 |
| `provision/lexical/no-rerank/glossary` | 14 | 0.607 | 0.857 | 0.893 | 0.750 | 0.784 | 0.9 | 1.1 |
| `provision/lexical/no-rerank/none` | 14 | 0.607 | 0.821 | 0.857 | 0.720 | 0.758 | 0.8 | 1.0 |
| `provision/lexical/rerank/glossary` | 14 | 0.536 | 0.857 | 0.857 | 0.702 | 0.747 | 1.1 | 1.5 |
| `provision/lexical/rerank/none` | 14 | 0.536 | 0.857 | 0.857 | 0.702 | 0.747 | 0.9 | 1.3 |
| `provision_header/dense/no-rerank/glossary` | 14 | 0.464 | 0.643 | 0.786 | 0.555 | 0.602 | 2.6 | 2.8 |
| `provision_header/dense/no-rerank/none` | 14 | 0.464 | 0.571 | 0.821 | 0.561 | 0.613 | 2.5 | 3.5 |
| `provision_header/dense/rerank/glossary` | 14 | 0.536 | 0.714 | 0.893 | 0.677 | 0.727 | 2.8 | 3.2 |
| `provision_header/dense/rerank/none` | 14 | 0.536 | 0.750 | 0.893 | 0.702 | 0.740 | 2.7 | 3.3 |
| `provision_header/hybrid/no-rerank/glossary` | 14 | 0.464 | 0.857 | 0.857 | 0.613 | 0.667 | 2.9 | 3.2 |
| `provision_header/hybrid/no-rerank/none` | 14 | 0.464 | 0.821 | 0.893 | 0.625 | 0.681 | 2.7 | 3.2 |
| `provision_header/hybrid/rerank/glossary` ★ | 14 | 0.536 | 0.786 | 0.893 | 0.681 | 0.726 | 3.2 | 3.4 |
| `provision_header/hybrid/rerank/none` | 14 | 0.536 | 0.821 | 0.929 | 0.708 | 0.753 | 3.0 | 3.6 |
| `provision_header/lexical/no-rerank/glossary` | 14 | 0.464 | 0.893 | 0.929 | 0.696 | 0.746 | 1.1 | 1.1 |
| `provision_header/lexical/no-rerank/none` | 14 | 0.500 | 0.821 | 0.893 | 0.722 | 0.740 | 0.8 | 1.0 |
| `provision_header/lexical/rerank/glossary` | 14 | 0.571 | 0.821 | 0.929 | 0.759 | 0.780 | 1.2 | 1.3 |
| `provision_header/lexical/rerank/none` | 14 | 0.571 | 0.821 | 0.929 | 0.759 | 0.782 | 1.0 | 1.2 |

### synthetic_regulator / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 13 | 0.577 | 0.808 | 1.000 | 0.723 | 0.744 | 1.0 | 1.2 |
| `fixed/dense/no-rerank/none` | 13 | 0.423 | 0.808 | 1.000 | 0.618 | 0.664 | 0.9 | 1.1 |
| `fixed/dense/rerank/glossary` | 13 | 0.500 | 0.808 | 1.000 | 0.667 | 0.702 | 1.3 | 1.6 |
| `fixed/dense/rerank/none` | 13 | 0.500 | 0.731 | 1.000 | 0.676 | 0.708 | 1.2 | 1.5 |
| `fixed/hybrid/no-rerank/glossary` | 13 | 0.577 | 0.808 | 1.000 | 0.740 | 0.758 | 1.2 | 1.9 |
| `fixed/hybrid/no-rerank/none` | 13 | 0.500 | 0.731 | 1.000 | 0.687 | 0.717 | 1.0 | 1.2 |
| `fixed/hybrid/rerank/glossary` | 13 | 0.423 | 0.808 | 1.000 | 0.652 | 0.693 | 1.4 | 1.6 |
| `fixed/hybrid/rerank/none` | 13 | 0.423 | 0.731 | 1.000 | 0.639 | 0.681 | 1.3 | 1.5 |
| `fixed/lexical/no-rerank/glossary` | 13 | 0.385 | 0.885 | 1.000 | 0.619 | 0.679 | 0.8 | 1.0 |
| `fixed/lexical/no-rerank/none` | 13 | 0.308 | 0.808 | 1.000 | 0.556 | 0.631 | 0.6 | 0.9 |
| `fixed/lexical/rerank/glossary` | 13 | 0.385 | 0.885 | 1.000 | 0.616 | 0.677 | 1.1 | 1.3 |
| `fixed/lexical/rerank/none` | 13 | 0.308 | 0.808 | 1.000 | 0.554 | 0.630 | 0.9 | 1.2 |
| `provision/dense/no-rerank/glossary` | 13 | 0.615 | 0.808 | 0.808 | 0.727 | 0.725 | 2.6 | 2.8 |
| `provision/dense/no-rerank/none` | 13 | 0.538 | 0.654 | 0.731 | 0.654 | 0.651 | 2.4 | 3.2 |
| `provision/dense/rerank/glossary` | 13 | 0.538 | 0.808 | 0.808 | 0.731 | 0.731 | 2.6 | 3.1 |
| `provision/dense/rerank/none` | 13 | 0.462 | 0.731 | 0.808 | 0.667 | 0.682 | 2.5 | 3.3 |
| `provision/hybrid/no-rerank/glossary` | 13 | 0.615 | 0.808 | 0.962 | 0.767 | 0.790 | 2.8 | 3.0 |
| `provision/hybrid/no-rerank/none` | 13 | 0.538 | 0.731 | 0.962 | 0.696 | 0.735 | 2.5 | 3.5 |
| `provision/hybrid/rerank/glossary` | 13 | 0.538 | 0.962 | 0.962 | 0.761 | 0.791 | 2.8 | 3.1 |
| `provision/hybrid/rerank/none` | 13 | 0.462 | 0.885 | 0.962 | 0.693 | 0.737 | 2.7 | 3.0 |
| `provision/lexical/no-rerank/glossary` | 13 | 0.538 | 0.808 | 1.000 | 0.727 | 0.777 | 0.9 | 1.1 |
| `provision/lexical/no-rerank/none` | 13 | 0.538 | 0.885 | 0.923 | 0.723 | 0.756 | 0.7 | 0.9 |
| `provision/lexical/rerank/glossary` | 13 | 0.615 | 0.962 | 1.000 | 0.800 | 0.835 | 1.0 | 1.3 |
| `provision/lexical/rerank/none` | 13 | 0.538 | 0.885 | 0.923 | 0.723 | 0.758 | 0.8 | 1.2 |
| `provision_header/dense/no-rerank/glossary` | 13 | 0.385 | 0.577 | 0.731 | 0.539 | 0.552 | 2.6 | 2.8 |
| `provision_header/dense/no-rerank/none` | 13 | 0.308 | 0.500 | 0.808 | 0.483 | 0.524 | 2.4 | 2.6 |
| `provision_header/dense/rerank/glossary` | 13 | 0.308 | 0.654 | 0.808 | 0.560 | 0.594 | 2.7 | 3.1 |
| `provision_header/dense/rerank/none` | 13 | 0.462 | 0.808 | 0.962 | 0.680 | 0.721 | 2.6 | 2.9 |
| `provision_header/hybrid/no-rerank/glossary` | 13 | 0.462 | 0.731 | 0.962 | 0.668 | 0.710 | 2.9 | 3.4 |
| `provision_header/hybrid/no-rerank/none` | 13 | 0.385 | 0.808 | 0.885 | 0.622 | 0.660 | 2.8 | 3.4 |
| `provision_header/hybrid/rerank/glossary` ★ | 13 | 0.538 | 0.885 | 0.962 | 0.782 | 0.801 | 3.0 | 3.3 |
| `provision_header/hybrid/rerank/none` | 13 | 0.538 | 0.808 | 0.885 | 0.731 | 0.742 | 2.9 | 3.6 |
| `provision_header/lexical/no-rerank/glossary` | 13 | 0.577 | 0.885 | 1.000 | 0.723 | 0.778 | 0.9 | 1.2 |
| `provision_header/lexical/no-rerank/none` | 13 | 0.577 | 0.808 | 0.923 | 0.718 | 0.757 | 0.8 | 1.2 |
| `provision_header/lexical/rerank/glossary` | 13 | 0.769 | 0.923 | 1.000 | 0.897 | 0.901 | 1.0 | 1.3 |
| `provision_header/lexical/rerank/none` | 13 | 0.769 | 0.846 | 0.923 | 0.859 | 0.853 | 0.9 | 1.1 |

### gh_public / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 18 | 0.167 | 0.250 | 0.306 | 0.230 | 0.244 | 36.3 | 50.0 |
| `fixed/dense/no-rerank/none` | 18 | 0.167 | 0.278 | 0.389 | 0.236 | 0.274 | 36.7 | 39.3 |
| `fixed/dense/rerank/glossary` | 18 | 0.278 | 0.500 | 0.528 | 0.377 | 0.401 | 38.2 | 40.8 |
| `fixed/dense/rerank/none` | 18 | 0.444 | 0.556 | 0.583 | 0.483 | 0.487 | 37.6 | 39.5 |
| `fixed/hybrid/no-rerank/glossary` | 18 | 0.250 | 0.778 | 0.861 | 0.472 | 0.534 | 42.4 | 46.0 |
| `fixed/hybrid/no-rerank/none` | 18 | 0.389 | 0.778 | 0.861 | 0.537 | 0.582 | 43.5 | 50.0 |
| `fixed/hybrid/rerank/glossary` | 18 | 0.417 | 0.778 | 0.861 | 0.579 | 0.622 | 42.4 | 45.1 |
| `fixed/hybrid/rerank/none` | 18 | 0.472 | 0.778 | 0.889 | 0.604 | 0.657 | 42.7 | 44.2 |
| `fixed/lexical/no-rerank/glossary` | 18 | 0.444 | 0.750 | 0.778 | 0.600 | 0.605 | 9.6 | 12.1 |
| `fixed/lexical/no-rerank/none` | 18 | 0.556 | 0.750 | 0.806 | 0.655 | 0.648 | 10.3 | 16.3 |
| `fixed/lexical/rerank/glossary` | 18 | 0.472 | 0.722 | 0.778 | 0.618 | 0.627 | 10.0 | 11.7 |
| `fixed/lexical/rerank/none` | 18 | 0.528 | 0.722 | 0.806 | 0.646 | 0.666 | 10.9 | 13.2 |
| `provision/dense/no-rerank/glossary` | 18 | 0.222 | 0.306 | 0.389 | 0.277 | 0.304 | 87.8 | 103.8 |
| `provision/dense/no-rerank/none` | 18 | 0.111 | 0.278 | 0.389 | 0.213 | 0.253 | 102.8 | 123.1 |
| `provision/dense/rerank/glossary` | 18 | 0.250 | 0.444 | 0.500 | 0.374 | 0.391 | 102.8 | 116.3 |
| `provision/dense/rerank/none` | 18 | 0.278 | 0.472 | 0.528 | 0.426 | 0.424 | 101.4 | 106.8 |
| `provision/hybrid/no-rerank/glossary` | 18 | 0.306 | 0.500 | 0.639 | 0.416 | 0.453 | 109.9 | 119.5 |
| `provision/hybrid/no-rerank/none` | 18 | 0.278 | 0.528 | 0.639 | 0.442 | 0.458 | 102.2 | 125.2 |
| `provision/hybrid/rerank/glossary` | 18 | 0.278 | 0.556 | 0.722 | 0.454 | 0.500 | 110.8 | 138.2 |
| `provision/hybrid/rerank/none` | 18 | 0.278 | 0.556 | 0.722 | 0.454 | 0.500 | 111.5 | 126.2 |
| `provision/lexical/no-rerank/glossary` | 18 | 0.361 | 0.611 | 0.667 | 0.508 | 0.531 | 14.7 | 18.4 |
| `provision/lexical/no-rerank/none` | 18 | 0.389 | 0.694 | 0.694 | 0.557 | 0.570 | 13.4 | 18.0 |
| `provision/lexical/rerank/glossary` | 18 | 0.278 | 0.556 | 0.667 | 0.457 | 0.491 | 14.7 | 18.3 |
| `provision/lexical/rerank/none` | 18 | 0.278 | 0.556 | 0.694 | 0.455 | 0.500 | 14.1 | 18.2 |
| `provision_header/dense/no-rerank/glossary` | 18 | 0.222 | 0.250 | 0.361 | 0.248 | 0.275 | 95.5 | 122.1 |
| `provision_header/dense/no-rerank/none` | 18 | 0.222 | 0.306 | 0.389 | 0.262 | 0.291 | 107.0 | 168.3 |
| `provision_header/dense/rerank/glossary` | 18 | 0.194 | 0.306 | 0.333 | 0.286 | 0.283 | 95.3 | 101.0 |
| `provision_header/dense/rerank/none` | 18 | 0.250 | 0.361 | 0.389 | 0.341 | 0.339 | 106.3 | 134.1 |
| `provision_header/hybrid/no-rerank/glossary` | 18 | 0.222 | 0.583 | 0.667 | 0.340 | 0.417 | 108.8 | 120.7 |
| `provision_header/hybrid/no-rerank/none` | 18 | 0.278 | 0.583 | 0.667 | 0.403 | 0.453 | 106.4 | 136.0 |
| `provision_header/hybrid/rerank/glossary` ★ | 18 | 0.278 | 0.500 | 0.722 | 0.441 | 0.487 | 107.6 | 117.5 |
| `provision_header/hybrid/rerank/none` | 18 | 0.278 | 0.500 | 0.722 | 0.444 | 0.489 | 111.5 | 130.6 |
| `provision_header/lexical/no-rerank/glossary` | 18 | 0.417 | 0.583 | 0.694 | 0.519 | 0.547 | 15.8 | 20.0 |
| `provision_header/lexical/no-rerank/none` | 18 | 0.444 | 0.611 | 0.750 | 0.564 | 0.586 | 14.5 | 19.1 |
| `provision_header/lexical/rerank/glossary` | 18 | 0.333 | 0.500 | 0.806 | 0.476 | 0.534 | 15.5 | 20.9 |
| `provision_header/lexical/rerank/none` | 18 | 0.333 | 0.500 | 0.778 | 0.478 | 0.529 | 14.9 | 17.8 |

### gh_public / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 17 | 0.147 | 0.294 | 0.382 | 0.242 | 0.266 | 37.8 | 42.4 |
| `fixed/dense/no-rerank/none` | 17 | 0.147 | 0.294 | 0.324 | 0.232 | 0.245 | 36.3 | 39.5 |
| `fixed/dense/rerank/glossary` | 17 | 0.176 | 0.324 | 0.382 | 0.290 | 0.289 | 38.7 | 40.1 |
| `fixed/dense/rerank/none` | 17 | 0.176 | 0.324 | 0.324 | 0.284 | 0.272 | 37.7 | 39.3 |
| `fixed/hybrid/no-rerank/glossary` | 17 | 0.294 | 0.441 | 0.559 | 0.406 | 0.414 | 41.7 | 44.3 |
| `fixed/hybrid/no-rerank/none` | 17 | 0.235 | 0.324 | 0.500 | 0.337 | 0.350 | 42.4 | 45.2 |
| `fixed/hybrid/rerank/glossary` | 17 | 0.176 | 0.441 | 0.588 | 0.334 | 0.366 | 42.5 | 54.7 |
| `fixed/hybrid/rerank/none` | 17 | 0.176 | 0.441 | 0.529 | 0.335 | 0.355 | 42.3 | 45.6 |
| `fixed/lexical/no-rerank/glossary` | 17 | 0.265 | 0.559 | 0.647 | 0.414 | 0.424 | 9.7 | 16.1 |
| `fixed/lexical/no-rerank/none` | 17 | 0.206 | 0.500 | 0.529 | 0.348 | 0.360 | 9.5 | 10.6 |
| `fixed/lexical/rerank/glossary` | 17 | 0.147 | 0.412 | 0.529 | 0.306 | 0.340 | 9.9 | 15.9 |
| `fixed/lexical/rerank/none` | 17 | 0.147 | 0.412 | 0.471 | 0.299 | 0.329 | 10.3 | 12.0 |
| `provision/dense/no-rerank/glossary` | 17 | 0.118 | 0.324 | 0.441 | 0.235 | 0.281 | 88.4 | 91.9 |
| `provision/dense/no-rerank/none` | 17 | 0.118 | 0.265 | 0.324 | 0.196 | 0.223 | 101.6 | 108.5 |
| `provision/dense/rerank/glossary` | 17 | 0.088 | 0.353 | 0.471 | 0.211 | 0.253 | 89.0 | 92.7 |
| `provision/dense/rerank/none` | 17 | 0.088 | 0.294 | 0.353 | 0.190 | 0.210 | 102.3 | 106.0 |
| `provision/hybrid/no-rerank/glossary` | 17 | 0.235 | 0.471 | 0.588 | 0.427 | 0.434 | 109.5 | 122.0 |
| `provision/hybrid/no-rerank/none` | 17 | 0.235 | 0.412 | 0.500 | 0.380 | 0.375 | 109.8 | 124.5 |
| `provision/hybrid/rerank/glossary` | 17 | 0.118 | 0.471 | 0.588 | 0.262 | 0.329 | 110.3 | 113.3 |
| `provision/hybrid/rerank/none` | 17 | 0.118 | 0.412 | 0.529 | 0.245 | 0.302 | 107.2 | 122.7 |
| `provision/lexical/no-rerank/glossary` | 17 | 0.324 | 0.618 | 0.735 | 0.507 | 0.546 | 14.4 | 15.9 |
| `provision/lexical/no-rerank/none` | 17 | 0.324 | 0.529 | 0.559 | 0.443 | 0.454 | 14.8 | 16.3 |
| `provision/lexical/rerank/glossary` | 17 | 0.118 | 0.529 | 0.647 | 0.262 | 0.345 | 15.3 | 18.6 |
| `provision/lexical/rerank/none` | 17 | 0.118 | 0.529 | 0.588 | 0.255 | 0.327 | 14.8 | 19.8 |
| `provision_header/dense/no-rerank/glossary` | 17 | 0.118 | 0.353 | 0.412 | 0.208 | 0.257 | 97.4 | 104.8 |
| `provision_header/dense/no-rerank/none` | 17 | 0.118 | 0.294 | 0.294 | 0.178 | 0.206 | 96.1 | 108.3 |
| `provision_header/dense/rerank/glossary` | 17 | 0.059 | 0.294 | 0.412 | 0.128 | 0.198 | 93.7 | 103.8 |
| `provision_header/dense/rerank/none` | 17 | 0.059 | 0.235 | 0.294 | 0.110 | 0.157 | 103.1 | 120.9 |
| `provision_header/hybrid/no-rerank/glossary` | 17 | 0.206 | 0.500 | 0.529 | 0.368 | 0.398 | 109.4 | 121.1 |
| `provision_header/hybrid/no-rerank/none` | 17 | 0.147 | 0.382 | 0.441 | 0.278 | 0.309 | 106.6 | 120.4 |
| `provision_header/hybrid/rerank/glossary` ★ | 17 | 0.118 | 0.382 | 0.588 | 0.259 | 0.331 | 109.7 | 114.9 |
| `provision_header/hybrid/rerank/none` | 17 | 0.059 | 0.324 | 0.559 | 0.215 | 0.292 | 111.2 | 131.5 |
| `provision_header/lexical/no-rerank/glossary` | 17 | 0.235 | 0.529 | 0.794 | 0.446 | 0.513 | 16.3 | 22.9 |
| `provision_header/lexical/no-rerank/none` | 17 | 0.294 | 0.441 | 0.618 | 0.407 | 0.439 | 15.5 | 17.1 |
| `provision_header/lexical/rerank/glossary` | 17 | 0.059 | 0.353 | 0.706 | 0.207 | 0.320 | 16.3 | 19.4 |
| `provision_header/lexical/rerank/none` | 17 | 0.059 | 0.353 | 0.618 | 0.191 | 0.288 | 15.6 | 19.1 |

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
