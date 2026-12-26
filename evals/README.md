# Evaluation assets

See `docs/EVALUATION_PLAN.md` for metrics and gates.

```text
evals/
  datasets/
    reg_qa.v1.{dev,test}.jsonl            # schema: dataset_schema.json
    reg_qa_adversarial.v1.dev.jsonl        # safety gate: injection, verdict bait, leaks, conflicts
    obligations.v1/                        # gold obligations per provision
    gap_cases.v1/                          # planted-gap labels per synthetic policy
    change_cases.v1/                       # gold provision and obligation changes per version pair
    routing.v1.jsonl
  reports/
    YYYY-MM-DD_<suite>_<profile>.md / .json # written by `make eval` / `make eval-local`
  baselines/
    retrieval.<profile>.json               # the regression gate compares against these
    answers.extractive.json
  dataset_schema.json
```

## Answer suite (M4)

- `uv run python -m financial_docs_copilot.evals.answers` (seconds; also the second half of `make eval`). Questions go through the real agent graph, in memory and offline.
- **The model is a stand-in**, not a language model: `adapters/llm/extractive.py` matches words and quotes sentences. Scores describe the pipeline and its checks. Real-model quality, cost and resistance to injection are unmeasured (INV-17).
- Configuration: `config/evals/answers.yaml`. Compares the corrective loop with a single shot on dev (M4-AT9). Citations are scored by position: the quoted words must overlap the gold provision's text.
- Injection: hostile notices (`tests/fixtures/hostile_regulator`) are run with and without their injected text, then again with a model double that obeys every injected instruction.
- `reg_qa_adversarial.v1` has a dev split only: it is a gate that must be at 100%, not a sample to estimate quality from. The stand-in's rules were adjusted while looking at it.
- During development the stand-in's first draft was run once on the `reg_qa.v1` **test** split by mistake and the output was seen. Its rules were then changed for problems seen on dev and the adversarial set only.

## Paid trial with a real model

- `uv run python -m financial_docs_copilot.evals.live --max-usd 5` (**costs money**; needs `LLM_API_KEY`). Synthetic dev questions only, stops at the cap, never part of `make eval` or CI. Read the answers in its JSON: no score checks whether a claim means what its quote says.

## Retrieval suite (M3)

- `make eval`: mock models (hash embeddings, word-overlap reranker), in-memory index, offline. CI runs it; on CI only the synthetic corpus is available (the real originals are git-ignored), so the real corpus shows as skipped.
- `make eval-local`: the published run. Local models (bge-small-en-v1.5, ms-marco MiniLM cross-encoder; `make setup-embeddings`) on a temporary Postgres database (`make up`).
- Grid and gates: `config/evals/retrieval.yaml`. Hard gates: out-of-force items = 0 (M3-AT2, checked independently through the agent tools' reader) and cross-tenant items = 0. Regression gate: no recall@5, MRR or nDCG@10 drop over 3 points against `baselines/retrieval.<profile>.json`, per corpus, split and configuration. A changed dataset makes the baseline not comparable (the gate fails) until a new baseline is committed with the change.
- `--update-baseline` rewrites the profile's baseline, only when the hard gates pass.
- Real corpus (`gh_public`): the manifest is unverified, so the harness treats it as verified **in memory, for measurement only** (see the assumption printed in every report and `financial_docs_copilot/evals/corpora.py`).

`reg_qa.v1` (76 questions: dev 39, test 37) was written by the project's author from the source text before any tuning: same-author labels, small sample, read the intervals. Questions without gold provisions (no-answer, out-of-force) aren't scored for retrieval; abstention is measured by the answer suite.

Rules: keep dev and test separate, never tune on test, record dataset sha256 in every report, and quote only measured results.
