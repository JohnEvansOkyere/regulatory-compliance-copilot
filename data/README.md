# Data directory

| Path | Contents | In git? |
|---|---|---|
| `corpus/manifest.yaml` | Curated list of public regulatory instruments and versions (metadata from official sources only) | yes |
| `corpus/files/` | Downloaded originals, re-fetchable by `scripts/fetch_corpus.py` and hash-verified | no |
| `synthetic_policies/` | Internal policies of **fictional** institutions, with planted gaps (ground truth in `evals/datasets/`) | yes |
| `synthetic/` | Generated scratch fixtures | no |

CI never depends on downloads. It uses `tests/fixtures/synthetic_regulator/` (a fictional regulator).

Never store real institution policies, customer data, credentials, or confidential documents here. Fictional
institutions must be clearly marked, e.g. "Akoma Microfinance Ltd (fictional)".
