# Retrieval evaluation: reg_qa.v1 (local profile)

- Generated: 2026-12-16 by `make eval` (`python -m financial_docs_copilot.evals`), commit `d29b612 (uncommitted changes)`
- Profile: **local**; index: **postgres**
- Embeddings: `BAAI/bge-small-en-v1.5 (sentence-transformers 6.3.0)`; reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2 (sentence-transformers 6.3.0)`
- Glossary: `glossary.v1`; top_k 10
- Config: `config/evals/retrieval.yaml` (sha256 `e84d46dbcb137f6e…`)
- Dataset `reg_qa.v1.dev.jsonl`: sha256 `9e965274aefa9c6e…`
- Dataset `reg_qa.v1.test.jsonl`: sha256 `b49852eaa61d2dec…`
- Corpus `synthetic_regulator`: manifest sha256 `77fe3165880f0727…`, 9 versions, 137 provisions; parsers: pypdf-text-layer 7.4.0, stdlib-html 1
- Corpus `gh_public`: manifest sha256 `e045087c29fde0cc…`, 12 versions, 4723 provisions; parsers: pypdf-text-layer 7.4.0, pypdf-text-layer+tesseract 7.4.0+5.5.0
  - **Evaluation assumption:** Manifest unverified (ADR-007). For measurement only, every entry is treated as verified and each non-draft version without a stated commencement day as in force from 1900-01-01; stated statuses and relations still apply. No real-corpus number says which text is law.
- Intervals: 95% percentile bootstrap, 1000 resamples, seed 20261215

Read this first: gold labels were written by the same author as the system (from the source text, before any tuning), and the dataset is small, hence wide intervals. Scores rank results; none is a confidence (INV-09). Questions without gold provisions (no-answer and out-of-force questions) aren't scored here; whether the system abstains is measured at answer level from M4. They still count in the hard gates. Initial target in docs/EVALUATION_PLAN.md: recall@5 ≥ 0.85. A target, not a result.

## Gates

| Gate | Result | Value |
|---|---|---|
| Out-of-force items returned (M3-AT2, hard) | pass | 0 of 38939 items checked |
| Cross-tenant items returned (hard) | pass | 0 (no tenant units are indexed before M6) |
| Regression vs baseline (M3-AT7) | pass | vs `evals/baselines/retrieval.local.json`, max drop 0.03 |

## Primary configuration: `provision_header/hybrid/rerank/glossary`

| Corpus | Split | n | recall@1 | recall@3 | recall@5 | recall@10 | mrr | ndcg@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| synthetic_regulator | dev | 14 | 0.786 [0.57, 0.96] | 0.857 [0.64, 1.00] | 0.929 [0.79, 1.00] | 1.000 [1.00, 1.00] | 0.879 [0.70, 1.00] | 0.906 [0.76, 1.00] | 273.1 | 332.7 |
| synthetic_regulator | test | 13 | 0.769 [0.58, 0.96] | 1.000 [1.00, 1.00] | 1.000 [1.00, 1.00] | 1.000 [1.00, 1.00] | 0.923 [0.81, 1.00] | 0.931 [0.85, 0.99] | 199.2 | 410.8 |
| gh_public | dev | 18 | 0.500 [0.28, 0.72] | 0.667 [0.47, 0.83] | 0.750 [0.56, 0.92] | 0.806 [0.61, 0.94] | 0.670 [0.47, 0.85] | 0.672 [0.51, 0.83] | 1360.4 | 1432.6 |
| gh_public | test | 17 | 0.471 [0.26, 0.68] | 0.647 [0.41, 0.88] | 0.765 [0.59, 0.94] | 0.853 [0.68, 1.00] | 0.614 [0.41, 0.81] | 0.671 [0.48, 0.83] | 1144.8 | 1411.3 |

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

Choose configurations on **dev**; test is shown so the final choice can be checked once, never to tune (EVALUATION_PLAN).

### synthetic_regulator / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 14 | 0.643 | 0.893 | 1.000 | 0.741 | 0.779 | 27.2 | 29.8 |
| `fixed/dense/no-rerank/none` | 14 | 0.679 | 0.893 | 1.000 | 0.798 | 0.807 | 27.3 | 33.8 |
| `fixed/dense/rerank/glossary` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 337.8 | 400.0 |
| `fixed/dense/rerank/none` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 311.9 | 353.2 |
| `fixed/hybrid/no-rerank/glossary` | 14 | 0.643 | 0.964 | 1.000 | 0.758 | 0.793 | 27.3 | 30.0 |
| `fixed/hybrid/no-rerank/none` | 14 | 0.643 | 0.964 | 1.000 | 0.770 | 0.804 | 30.4 | 39.3 |
| `fixed/hybrid/rerank/glossary` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 333.3 | 467.1 |
| `fixed/hybrid/rerank/none` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 331.7 | 412.4 |
| `fixed/lexical/no-rerank/glossary` | 14 | 0.643 | 0.893 | 1.000 | 0.780 | 0.808 | 4.7 | 6.8 |
| `fixed/lexical/no-rerank/none` | 14 | 0.643 | 0.893 | 1.000 | 0.776 | 0.807 | 4.8 | 8.2 |
| `fixed/lexical/rerank/glossary` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 272.0 | 302.1 |
| `fixed/lexical/rerank/none` | 14 | 0.893 | 1.000 | 1.000 | 0.952 | 0.937 | 238.9 | 332.4 |
| `provision/dense/no-rerank/glossary` | 14 | 0.536 | 0.821 | 0.929 | 0.708 | 0.759 | 25.6 | 30.5 |
| `provision/dense/no-rerank/none` | 14 | 0.536 | 0.750 | 0.929 | 0.681 | 0.741 | 35.8 | 47.1 |
| `provision/dense/rerank/glossary` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 237.9 | 295.4 |
| `provision/dense/rerank/none` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 181.7 | 304.8 |
| `provision/hybrid/no-rerank/glossary` | 14 | 0.607 | 0.821 | 0.929 | 0.730 | 0.778 | 28.9 | 35.1 |
| `provision/hybrid/no-rerank/none` | 14 | 0.607 | 0.750 | 0.929 | 0.720 | 0.767 | 28.5 | 35.3 |
| `provision/hybrid/rerank/glossary` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 245.7 | 301.7 |
| `provision/hybrid/rerank/none` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 266.1 | 389.7 |
| `provision/lexical/no-rerank/glossary` | 14 | 0.357 | 0.750 | 0.929 | 0.554 | 0.646 | 6.5 | 7.2 |
| `provision/lexical/no-rerank/none` | 14 | 0.357 | 0.750 | 0.857 | 0.542 | 0.626 | 7.8 | 9.9 |
| `provision/lexical/rerank/glossary` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 230.5 | 282.9 |
| `provision/lexical/rerank/none` | 14 | 0.679 | 0.857 | 0.929 | 0.794 | 0.825 | 230.5 | 288.5 |
| `provision_header/dense/no-rerank/glossary` | 14 | 0.714 | 0.893 | 1.000 | 0.848 | 0.863 | 21.1 | 26.9 |
| `provision_header/dense/no-rerank/none` | 14 | 0.714 | 0.857 | 1.000 | 0.838 | 0.869 | 23.3 | 24.7 |
| `provision_header/dense/rerank/glossary` | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 238.9 | 296.6 |
| `provision_header/dense/rerank/none` | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 269.3 | 315.8 |
| `provision_header/hybrid/no-rerank/glossary` | 14 | 0.643 | 0.821 | 0.929 | 0.798 | 0.809 | 28.1 | 30.4 |
| `provision_header/hybrid/no-rerank/none` | 14 | 0.643 | 0.857 | 0.929 | 0.794 | 0.817 | 31.9 | 37.2 |
| `provision_header/hybrid/rerank/glossary` ★ | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 273.1 | 332.7 |
| `provision_header/hybrid/rerank/none` | 14 | 0.786 | 0.929 | 1.000 | 0.879 | 0.906 | 276.8 | 293.9 |
| `provision_header/lexical/no-rerank/glossary` | 14 | 0.321 | 0.714 | 0.929 | 0.536 | 0.616 | 9.7 | 10.7 |
| `provision_header/lexical/no-rerank/none` | 14 | 0.321 | 0.750 | 0.857 | 0.526 | 0.599 | 9.4 | 10.9 |
| `provision_header/lexical/rerank/glossary` | 14 | 0.786 | 0.857 | 0.929 | 0.865 | 0.879 | 274.1 | 372.3 |
| `provision_header/lexical/rerank/none` | 14 | 0.786 | 0.857 | 0.929 | 0.865 | 0.879 | 311.8 | 487.8 |

### synthetic_regulator / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 13 | 0.577 | 0.885 | 1.000 | 0.766 | 0.779 | 22.8 | 27.0 |
| `fixed/dense/no-rerank/none` | 13 | 0.731 | 0.885 | 1.000 | 0.843 | 0.836 | 28.0 | 31.5 |
| `fixed/dense/rerank/glossary` | 13 | 0.885 | 0.923 | 1.000 | 0.934 | 0.913 | 320.4 | 358.7 |
| `fixed/dense/rerank/none` | 13 | 0.885 | 0.923 | 1.000 | 0.934 | 0.913 | 324.2 | 346.5 |
| `fixed/hybrid/no-rerank/glossary` | 13 | 0.500 | 0.885 | 1.000 | 0.708 | 0.734 | 28.4 | 29.4 |
| `fixed/hybrid/no-rerank/none` | 13 | 0.654 | 0.885 | 1.000 | 0.808 | 0.810 | 23.6 | 26.3 |
| `fixed/hybrid/rerank/glossary` | 13 | 0.885 | 0.923 | 1.000 | 0.934 | 0.913 | 356.9 | 508.6 |
| `fixed/hybrid/rerank/none` | 13 | 0.885 | 0.923 | 1.000 | 0.934 | 0.913 | 330.7 | 450.9 |
| `fixed/lexical/no-rerank/glossary` | 13 | 0.654 | 0.808 | 0.962 | 0.761 | 0.757 | 4.4 | 5.1 |
| `fixed/lexical/no-rerank/none` | 13 | 0.577 | 0.731 | 0.885 | 0.699 | 0.692 | 4.2 | 5.9 |
| `fixed/lexical/rerank/glossary` | 13 | 0.885 | 0.885 | 0.962 | 0.934 | 0.889 | 241.1 | 337.2 |
| `fixed/lexical/rerank/none` | 13 | 0.808 | 0.808 | 0.885 | 0.857 | 0.812 | 238.3 | 344.2 |
| `provision/dense/no-rerank/glossary` | 13 | 0.769 | 0.962 | 0.962 | 0.910 | 0.903 | 31.5 | 32.8 |
| `provision/dense/no-rerank/none` | 13 | 0.846 | 0.962 | 0.962 | 0.962 | 0.942 | 25.2 | 30.9 |
| `provision/dense/rerank/glossary` | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.934 | 171.6 | 282.6 |
| `provision/dense/rerank/none` | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.934 | 224.5 | 377.6 |
| `provision/hybrid/no-rerank/glossary` | 13 | 0.769 | 0.962 | 0.962 | 0.910 | 0.903 | 35.6 | 41.4 |
| `provision/hybrid/no-rerank/none` | 13 | 0.692 | 0.962 | 0.962 | 0.885 | 0.885 | 25.0 | 31.3 |
| `provision/hybrid/rerank/glossary` | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.934 | 246.7 | 378.8 |
| `provision/hybrid/rerank/none` | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.934 | 234.4 | 315.7 |
| `provision/lexical/no-rerank/glossary` | 13 | 0.538 | 0.885 | 0.962 | 0.759 | 0.788 | 6.3 | 7.0 |
| `provision/lexical/no-rerank/none` | 13 | 0.462 | 0.808 | 0.885 | 0.705 | 0.730 | 6.4 | 7.8 |
| `provision/lexical/rerank/glossary` | 13 | 0.846 | 0.962 | 0.962 | 0.962 | 0.942 | 243.6 | 408.6 |
| `provision/lexical/rerank/none` | 13 | 0.769 | 0.885 | 0.885 | 0.885 | 0.865 | 213.2 | 239.3 |
| `provision_header/dense/no-rerank/glossary` | 13 | 0.769 | 0.962 | 0.962 | 0.885 | 0.901 | 24.2 | 30.5 |
| `provision_header/dense/no-rerank/none` | 13 | 0.769 | 0.962 | 0.962 | 0.859 | 0.881 | 20.9 | 23.8 |
| `provision_header/dense/rerank/glossary` | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.931 | 212.6 | 289.7 |
| `provision_header/dense/rerank/none` | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.931 | 237.7 | 361.6 |
| `provision_header/hybrid/no-rerank/glossary` | 13 | 0.731 | 0.962 | 0.962 | 0.885 | 0.890 | 25.2 | 31.9 |
| `provision_header/hybrid/no-rerank/none` | 13 | 0.808 | 0.962 | 0.962 | 0.923 | 0.918 | 24.1 | 29.4 |
| `provision_header/hybrid/rerank/glossary` ★ | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.931 | 199.2 | 410.8 |
| `provision_header/hybrid/rerank/none` | 13 | 0.769 | 1.000 | 1.000 | 0.923 | 0.931 | 284.1 | 326.8 |
| `provision_header/lexical/no-rerank/glossary` | 13 | 0.538 | 0.808 | 0.962 | 0.744 | 0.770 | 8.7 | 10.8 |
| `provision_header/lexical/no-rerank/none` | 13 | 0.538 | 0.731 | 0.885 | 0.718 | 0.731 | 7.9 | 9.5 |
| `provision_header/lexical/rerank/glossary` | 13 | 0.846 | 0.962 | 0.962 | 0.962 | 0.936 | 214.6 | 429.6 |
| `provision_header/lexical/rerank/none` | 13 | 0.769 | 0.885 | 0.885 | 0.885 | 0.859 | 203.4 | 311.2 |

### gh_public / dev

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 18 | 0.472 | 0.778 | 0.806 | 0.603 | 0.605 | 34.2 | 41.1 |
| `fixed/dense/no-rerank/none` | 18 | 0.472 | 0.778 | 0.806 | 0.622 | 0.621 | 37.6 | 44.4 |
| `fixed/dense/rerank/glossary` | 18 | 0.556 | 0.778 | 0.861 | 0.677 | 0.677 | 528.3 | 664.7 |
| `fixed/dense/rerank/none` | 18 | 0.556 | 0.778 | 0.861 | 0.678 | 0.678 | 551.1 | 720.7 |
| `fixed/hybrid/no-rerank/glossary` | 18 | 0.361 | 0.667 | 0.861 | 0.542 | 0.573 | 48.1 | 59.4 |
| `fixed/hybrid/no-rerank/none` | 18 | 0.361 | 0.667 | 0.833 | 0.545 | 0.572 | 46.3 | 61.3 |
| `fixed/hybrid/rerank/glossary` | 18 | 0.556 | 0.750 | 0.889 | 0.650 | 0.668 | 507.2 | 677.1 |
| `fixed/hybrid/rerank/none` | 18 | 0.556 | 0.806 | 0.944 | 0.675 | 0.700 | 530.3 | 676.4 |
| `fixed/lexical/no-rerank/glossary` | 18 | 0.250 | 0.472 | 0.583 | 0.379 | 0.384 | 22.4 | 28.7 |
| `fixed/lexical/no-rerank/none` | 18 | 0.250 | 0.417 | 0.583 | 0.367 | 0.370 | 21.4 | 24.9 |
| `fixed/lexical/rerank/glossary` | 18 | 0.444 | 0.611 | 0.722 | 0.546 | 0.553 | 494.2 | 871.6 |
| `fixed/lexical/rerank/none` | 18 | 0.472 | 0.611 | 0.722 | 0.574 | 0.570 | 495.2 | 741.2 |
| `provision/dense/no-rerank/glossary` | 18 | 0.361 | 0.667 | 0.806 | 0.543 | 0.589 | 43.7 | 45.7 |
| `provision/dense/no-rerank/none` | 18 | 0.389 | 0.667 | 0.833 | 0.595 | 0.623 | 43.2 | 52.2 |
| `provision/dense/rerank/glossary` | 18 | 0.528 | 0.861 | 0.861 | 0.732 | 0.745 | 888.5 | 1261.3 |
| `provision/dense/rerank/none` | 18 | 0.528 | 0.917 | 0.917 | 0.743 | 0.767 | 845.1 | 1213.9 |
| `provision/hybrid/no-rerank/glossary` | 18 | 0.250 | 0.389 | 0.750 | 0.391 | 0.462 | 54.6 | 65.2 |
| `provision/hybrid/no-rerank/none` | 18 | 0.194 | 0.472 | 0.833 | 0.392 | 0.481 | 52.3 | 60.3 |
| `provision/hybrid/rerank/glossary` | 18 | 0.528 | 0.833 | 0.833 | 0.732 | 0.728 | 1333.2 | 1447.8 |
| `provision/hybrid/rerank/none` | 18 | 0.528 | 0.889 | 0.889 | 0.745 | 0.752 | 1357.6 | 1492.0 |
| `provision/lexical/no-rerank/glossary` | 18 | 0.056 | 0.139 | 0.306 | 0.137 | 0.167 | 26.4 | 39.4 |
| `provision/lexical/no-rerank/none` | 18 | 0.056 | 0.139 | 0.250 | 0.131 | 0.151 | 27.4 | 39.1 |
| `provision/lexical/rerank/glossary` | 18 | 0.278 | 0.417 | 0.417 | 0.380 | 0.374 | 1356.8 | 1435.1 |
| `provision/lexical/rerank/none` | 18 | 0.278 | 0.417 | 0.417 | 0.380 | 0.374 | 1358.6 | 1437.3 |
| `provision_header/dense/no-rerank/glossary` | 18 | 0.361 | 0.722 | 0.806 | 0.542 | 0.587 | 39.3 | 45.5 |
| `provision_header/dense/no-rerank/none` | 18 | 0.417 | 0.722 | 0.750 | 0.581 | 0.601 | 39.7 | 51.2 |
| `provision_header/dense/rerank/glossary` | 18 | 0.528 | 0.778 | 0.833 | 0.668 | 0.692 | 806.8 | 1138.5 |
| `provision_header/dense/rerank/none` | 18 | 0.528 | 0.778 | 0.778 | 0.662 | 0.675 | 680.9 | 1022.1 |
| `provision_header/hybrid/no-rerank/glossary` | 18 | 0.306 | 0.500 | 0.806 | 0.457 | 0.522 | 53.2 | 75.7 |
| `provision_header/hybrid/no-rerank/none` | 18 | 0.361 | 0.639 | 0.833 | 0.521 | 0.582 | 55.4 | 75.1 |
| `provision_header/hybrid/rerank/glossary` ★ | 18 | 0.500 | 0.750 | 0.806 | 0.670 | 0.672 | 1360.4 | 1432.6 |
| `provision_header/hybrid/rerank/none` | 18 | 0.500 | 0.833 | 0.833 | 0.676 | 0.699 | 1375.9 | 1474.3 |
| `provision_header/lexical/no-rerank/glossary` | 18 | 0.139 | 0.139 | 0.361 | 0.195 | 0.219 | 30.2 | 50.0 |
| `provision_header/lexical/no-rerank/none` | 18 | 0.139 | 0.194 | 0.361 | 0.201 | 0.224 | 29.8 | 50.1 |
| `provision_header/lexical/rerank/glossary` | 18 | 0.389 | 0.528 | 0.528 | 0.477 | 0.479 | 1354.3 | 1452.8 |
| `provision_header/lexical/rerank/none` | 18 | 0.389 | 0.528 | 0.528 | 0.477 | 0.479 | 1358.0 | 1439.1 |

### gh_public / test

| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| `fixed/dense/no-rerank/glossary` | 17 | 0.353 | 0.765 | 0.794 | 0.531 | 0.563 | 35.0 | 40.2 |
| `fixed/dense/no-rerank/none` | 17 | 0.353 | 0.647 | 0.676 | 0.490 | 0.512 | 35.1 | 39.3 |
| `fixed/dense/rerank/glossary` | 17 | 0.294 | 0.647 | 0.824 | 0.505 | 0.573 | 558.5 | 739.2 |
| `fixed/dense/rerank/none` | 17 | 0.294 | 0.647 | 0.765 | 0.497 | 0.562 | 537.7 | 1089.9 |
| `fixed/hybrid/no-rerank/glossary` | 17 | 0.500 | 0.618 | 0.765 | 0.582 | 0.567 | 46.4 | 56.8 |
| `fixed/hybrid/no-rerank/none` | 17 | 0.382 | 0.500 | 0.647 | 0.463 | 0.472 | 42.3 | 51.9 |
| `fixed/hybrid/rerank/glossary` | 17 | 0.294 | 0.706 | 0.912 | 0.512 | 0.596 | 540.0 | 685.3 |
| `fixed/hybrid/rerank/none` | 17 | 0.294 | 0.706 | 0.735 | 0.492 | 0.551 | 543.3 | 636.3 |
| `fixed/lexical/no-rerank/glossary` | 17 | 0.235 | 0.559 | 0.647 | 0.401 | 0.411 | 20.4 | 29.6 |
| `fixed/lexical/no-rerank/none` | 17 | 0.118 | 0.441 | 0.529 | 0.284 | 0.317 | 20.5 | 26.5 |
| `fixed/lexical/rerank/glossary` | 17 | 0.235 | 0.588 | 0.765 | 0.467 | 0.504 | 515.3 | 700.3 |
| `fixed/lexical/rerank/none` | 17 | 0.176 | 0.529 | 0.588 | 0.388 | 0.403 | 525.3 | 683.2 |
| `provision/dense/no-rerank/glossary` | 17 | 0.294 | 0.676 | 0.794 | 0.524 | 0.573 | 44.0 | 46.9 |
| `provision/dense/no-rerank/none` | 17 | 0.294 | 0.618 | 0.676 | 0.497 | 0.526 | 39.9 | 45.7 |
| `provision/dense/rerank/glossary` | 17 | 0.471 | 0.735 | 0.735 | 0.623 | 0.644 | 906.8 | 1079.4 |
| `provision/dense/rerank/none` | 17 | 0.471 | 0.676 | 0.676 | 0.608 | 0.619 | 855.5 | 1046.3 |
| `provision/hybrid/no-rerank/glossary` | 17 | 0.088 | 0.353 | 0.676 | 0.242 | 0.332 | 49.7 | 59.3 |
| `provision/hybrid/no-rerank/none` | 17 | 0.088 | 0.353 | 0.559 | 0.229 | 0.296 | 48.9 | 57.1 |
| `provision/hybrid/rerank/glossary` | 17 | 0.412 | 0.676 | 0.735 | 0.570 | 0.602 | 1138.7 | 1427.4 |
| `provision/hybrid/rerank/none` | 17 | 0.412 | 0.618 | 0.618 | 0.549 | 0.560 | 1168.8 | 1438.9 |
| `provision/lexical/no-rerank/glossary` | 17 | 0.059 | 0.088 | 0.265 | 0.091 | 0.127 | 22.7 | 31.9 |
| `provision/lexical/no-rerank/none` | 17 | 0.059 | 0.088 | 0.147 | 0.078 | 0.091 | 21.8 | 30.4 |
| `provision/lexical/rerank/glossary` | 17 | 0.147 | 0.265 | 0.324 | 0.233 | 0.239 | 1158.5 | 1417.3 |
| `provision/lexical/rerank/none` | 17 | 0.147 | 0.206 | 0.265 | 0.203 | 0.201 | 1153.0 | 1378.0 |
| `provision_header/dense/no-rerank/glossary` | 17 | 0.471 | 0.765 | 0.765 | 0.587 | 0.622 | 41.6 | 45.7 |
| `provision_header/dense/no-rerank/none` | 17 | 0.412 | 0.706 | 0.765 | 0.529 | 0.577 | 39.2 | 43.0 |
| `provision_header/dense/rerank/glossary` | 17 | 0.500 | 0.794 | 0.853 | 0.674 | 0.701 | 851.1 | 1168.0 |
| `provision_header/dense/rerank/none` | 17 | 0.500 | 0.735 | 0.794 | 0.647 | 0.666 | 808.7 | 1158.8 |
| `provision_header/hybrid/no-rerank/glossary` | 17 | 0.235 | 0.471 | 0.794 | 0.371 | 0.464 | 48.7 | 72.6 |
| `provision_header/hybrid/no-rerank/none` | 17 | 0.176 | 0.412 | 0.647 | 0.303 | 0.380 | 47.7 | 66.2 |
| `provision_header/hybrid/rerank/glossary` ★ | 17 | 0.471 | 0.765 | 0.853 | 0.614 | 0.671 | 1144.8 | 1411.3 |
| `provision_header/hybrid/rerank/none` | 17 | 0.471 | 0.647 | 0.765 | 0.583 | 0.626 | 1165.4 | 1528.2 |
| `provision_header/lexical/no-rerank/glossary` | 17 | 0.059 | 0.235 | 0.294 | 0.120 | 0.166 | 23.7 | 44.1 |
| `provision_header/lexical/no-rerank/none` | 17 | 0.059 | 0.176 | 0.235 | 0.100 | 0.137 | 23.6 | 39.4 |
| `provision_header/lexical/rerank/glossary` | 17 | 0.235 | 0.471 | 0.471 | 0.345 | 0.376 | 1242.8 | 1408.0 |
| `provision_header/lexical/rerank/none` | 17 | 0.235 | 0.353 | 0.353 | 0.314 | 0.324 | 1331.2 | 1774.2 |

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
