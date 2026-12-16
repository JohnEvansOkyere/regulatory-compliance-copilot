# Evaluation assets

See `docs/EVALUATION_PLAN.md` for metrics and gates.

```text
evals/
  datasets/
    reg_qa.v1.{dev,test}.jsonl            # schema: dataset_schema.json
    reg_qa_adversarial.v1.jsonl
    obligations.v1/                        # gold obligations per provision
    gap_cases.v1/                          # planted-gap labels per synthetic policy
    change_cases.v1/                       # gold provision and obligation changes per version pair
    routing.v1.jsonl
  reports/
    YYYY-MM-DD_<suite>_<profile>.md / .json # written by `make eval` / `make eval-local`
  baselines/
    retrieval.<profile>.json               # the regression gate compares against these
  dataset_schema.json
```

## Retrieval suite (M3)

- `make eval`: mock models (hash embeddings, word-overlap reranker), in-memory index, offline. CI runs it; on CI only the synthetic corpus is available (the real originals are git-ignored), so the real corpus shows as skipped.
- `make eval-local`: the published run. Local models (bge-small-en-v1.5, ms-marco MiniLM cross-encoder; `make setup-embeddings`) on a temporary Postgres database (`make up`).
- Grid and gates: `config/evals/retrieval.yaml`. Hard gates: out-of-force items = 0 (M3-AT2, checked independently through the agent tools' reader) and cross-tenant items = 0. Regression gate: no recall@5, MRR or nDCG@10 drop over 3 points against `baselines/retrieval.<profile>.json`, per corpus, split and configuration. A changed dataset makes the baseline not comparable (the gate fails) until a new baseline is committed with the change.
- `--update-baseline` rewrites the profile's baseline, only when the hard gates pass.
- Real corpus (`gh_public`): the manifest is unverified, so the harness treats it as verified **in memory, for measurement only** (see the assumption printed in every report and `financial_docs_copilot/evals/corpora.py`).

`reg_qa.v1` (76 questions: dev 39, test 37) was written by the project's author from the source text before any tuning: same-author labels, small sample, read the intervals. Questions without gold provisions (no-answer, out-of-force) aren't scored for retrieval; abstention is measured from M4.

Rules: keep dev and test separate, never tune on test, record dataset sha256 in every report, and quote only measured results.
