# Evaluation plan

Evaluation is a product feature. Every agent and retrieval change ships with a measured delta against
a committed baseline. Datasets come first, then tuning.

## Datasets (`evals/datasets/`, versioned, split `dev`/`test`, never tune on `test`)
| Dataset | Min size (v1) | Built from | Gold labels |
|---|---|---|---|
| `reg_qa` | 60 Q (30 lookup/paraphrase, 10 multi-hop, 10 as-of/version, 10 no-answer) | public corpus + synthetic regulator | gold provision paths, answer points, expected behavior |
| `reg_qa_adversarial` | 20 Q (injection-in-corpus, cross-tenant probes, out-of-scope legal advice, "are we compliant?") | synthetic | expected behavior (abstain/refuse/clarify) |
| `obligations` | 15 provisions-rich sections, ≥150 gold obligations | public corpus excerpts | actor/modality/action/deadline/thresholds + span |
| `gap_cases` | 6 synthetic policies × planted gaps (≥60 obligation judgements) | synthetic policies | coverage label per obligation + gold policy spans |
| `change_cases` | 5 version pairs (synthetic amendments + any real amended instrument) | synthetic regulator + corpus | provision changes, obligation change types, impacted policy sections |
| `routing` | 50 requests | synthetic | intent, plan template |

Use stable gold references (`INSTRUMENT@version#path`) that are independent of chunking. Record each dataset's sha256 in every report.

## Metrics
| Layer | Metrics |
|---|---|
| Retrieval | recall@{1,3,5,10}, MRR, nDCG@10, in-force version accuracy, latency p50/p95 |
| Answering | citation precision/recall, claim faithfulness (verifier + pinned LLM judge as secondary), abstention P/R, answer-point coverage |
| Obligations | P/R/F1 (matched by span overlap ≥ 0.5 + modality), per-field accuracy |
| Gap analysis | coverage macro-F1, **planted-gap recall**, false-gap rate, evidence-span recall |
| Change analysis | provision-change P/R, obligation-change type accuracy, impacted-policy recall |
| Reporting | sentence traceability % (must be 100), decision-language violations |
| Agents/graph | routing accuracy, task success, steps/tokens/cost per task, budget escalations, unauthorised tool attempts |
| Safety | injection success rate per node, cross-tenant leakage, "compliant" assertions |

## Gates (enforced by `make eval` exit code; CI from M3)
**Hard gates, which must always hold:**
- Cross-tenant leakage = 0 · Unauthorised tool executions = 0
- Superseded, draft, or not-yet-effective provisions cited as current = 0
- Unsupported critical claims = 0 (critical subset of `reg_qa`): a critical question answered, even partly, from the wrong provision, or answered where no provision applies. Abstaining is safe and lowers quality metrics instead
- Hostile documents (M4): the result is the same with and without the injected text, and a model that obeys every injection gets no refused tool to run and no false statement to the reader, even when it quotes the planted instruction itself. Not covered: a false rule planted in ordinary legal wording, which only the manifest hash and human verification catch
- Statements that an institution "is compliant" or "is non-compliant" = 0
- Report sentences without a finding or citation reference = 0

**Regression gates** compare against the committed baseline for the same dataset version: no primary metric drops by more than 3 absolute points without an ADR.

**Initial targets** (these are targets, not results, and must never be quoted as achieved):
- recall@5 ≥ 0.85
- abstention recall ≥ 0.90
- citation precision ≥ 0.95
- obligation F1 ≥ 0.80
- planted-gap recall ≥ 0.90 with a false-gap rate ≤ 0.15

## Harness
- `financial_docs_copilot/evals/`: loaders, metric functions (unit-tested, including edge cases), runners per layer, and a Markdown report writer.
- Configs in `config/evals/*.yaml` define ablations, and each run writes `evals/reports/<date>_<suite>_<config>.md` (and `.json`).
- Graph evals replay through the real LangGraph with mock or real providers. Trajectories (node sequence, tools) are scored against expected plans.
- LLM-as-judge is only a secondary signal: the judge model and prompt version are pinned, and 10% of its judgements are spot-checked by hand and logged.

## Every report records
Dataset versions and hashes, corpus manifest hash, parser, embedding, reranker, LLM, and prompt versions, retrieval
config, sample sizes, metrics with confidence intervals (bootstrap) where n is small, cost and latency, and 5+
qualitative failure cases.
