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
    YYYY-MM-DD_<suite>_<config>.md / .json # written by `make eval`; committed baselines
  dataset_schema.json
```

Rules: keep dev and test separate, never tune on test, record dataset sha256 in every report, and quote only measured results.
