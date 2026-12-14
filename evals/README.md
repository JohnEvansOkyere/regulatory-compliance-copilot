# Evaluation assets

Keep versioned synthetic datasets and gold labels here. Never place real customer or confidential institutional documents in this directory.

Recommended layout:
```text
evals/
  datasets/
    policy_qa_v1.jsonl
    policy_qa_gold_v1.jsonl
    extraction_packs_v1/
  reports/
    YYYY-MM-DD_experiment_name.md
  dataset_schema.json
```

Separate development and held-out test sets. Record hashes and dataset versions in every report.
