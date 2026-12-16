# RegComply GH: Regulatory Compliance Copilot

**A multi-agent, evidence-grounded RAG system that helps compliance teams at Ghanaian banks, fintechs, and
microfinance institutions know what the rules require, find where their policies fall short, and act on
regulatory change.** Every finding cites the exact clause, and every decision stays with a human.

> ⚠️ Demonstrator built on public regulatory texts and **synthetic** internal policies. Not legal advice, not a
> compliance certification, and not production software. See [limitations](#limitations).

![status](https://img.shields.io/badge/status-M0-yellow) ![python](https://img.shields.io/badge/python-3.12-blue) ![agents](https://img.shields.io/badge/agents-LangGraph-purple) ![evals](https://img.shields.io/badge/evals-gated%20in%20CI-green)

## Three modules
| | Module | What a compliance officer gets |
|---|---|---|
| A | **Regulatory Knowledge Assistant** | Answers resolved *as of a date*, with clause-level verified citations, amendment chains, abstention when evidence is thin, and conflict flags |
| B | **Policy Gap Analyzer** | Upload a policy and get a per-obligation coverage matrix (covered / partial / missing / unclear) with evidence from both sides, suggested risk, and suggested action, each finding reviewed by a human |
| C | **Regulatory Change Analyzer** | Two versions of a directive → changed obligations (new / tightened / relaxed), affected policy sections, and remediation tasks drafted for approval |

## Architecture

```mermaid
flowchart TB
  START((request)) --> SUP{Supervisor}
  SUP -->|question| RRA[Regulatory Research Agent<br/>corrective · multi-hop · tool use]
  RRA --> CV[[Citation verifier]] --> SUP
  SUP -->|policy| PAA[Policy Analysis Agent] --> GAA[Gap Analysis Agent<br/>fan-out per obligation]
  GAA --> H1{{Human review}} --> SUP
  SUP -->|new version| RMA[Regulatory Monitoring Agent] --> H2{{Approve tasks}} --> SUP
  SUP --> REP[Reporting Agent] --> H3{{Approve publication}} --> END((done))
```

- **Six agents on a LangGraph state graph:** typed shared state, allow-listed tools with tenant scope injected (never chosen by the LLM), per-agent budgets, human-in-the-loop interrupts on every state change, and durable Postgres checkpoints. → [Agentic design](docs/AGENTIC_DESIGN.md)
- **Time-aware hybrid RAG:** a provision-tree ingestion pipeline, contextual retrieval units, FTS + pgvector, RRF, cross-encoder reranking, definition and cross-reference expansion, and deterministic in-force resolution. → [RAG design](docs/RAG_DESIGN.md)
- **Obligation register:** atomic, cited, human-verified "shall" requirements with lineage across versions. This is the unit gap and change analysis run on.
- **Ports & adapters:** Claude, OpenAI, or fully local models (Ollama/vLLM). On-prem capable. → [Architecture](docs/ARCHITECTURE.md)

## Engineering signals
| Concern | How it's handled |
|---|---|
| Hallucinated citations | Quote ⊂ provision verification, done deterministically. Unverifiable claims are dropped, and the system abstains |
| Outdated regulation | Status, effective dates, and amendment chains resolved in code and filtered inside the query |
| Agent overreach | Read/draft-only tools, allow-lists, and HITL interrupts. The system never asserts "compliant" (eval hard gate) |
| Multi-tenancy | Scope injected from the principal + Postgres Row-Level Security, tested with deliberate leaks |
| Prompt injection | A red-team eval suite across nodes, with hard gates in CI |
| Auditability | Every run traced (steps, tools, model/prompt versions, tokens, cost), and an append-only audit trail |
| Measurement | Ablation reports for retrieval, answers, obligations, gaps, and changes, with CI gates on regressions |

## Results
Measured results are published only once a committed report exists in [`evals/reports/`](evals/reports/) (consolidated in `docs/BENCHMARK.md` at M10).

- **Retrieval (M3):** [published ablation report](evals/reports/2026-12-16_retrieval_local.md) (local models on Postgres; 36 configurations, `reg_qa.v1`, bootstrap intervals, failure cases). Read its caveats: same-author gold labels, small sample, and an unverified real-corpus manifest treated as verified for measurement only. CI runs the offline [mock-profile report](evals/reports/2026-12-16_retrieval_mock.md) as a regression gate.
There are none yet, by design.

## Status
See [docs/PROGRESS.md](docs/PROGRESS.md) and the [milestone plan](docs/milestones/README.md) (M0 → M10).

## Quickstart
Requires [uv](https://docs.astral.sh/uv/) and Docker.
```bash
make setup    # deps + .env
make check    # lint + types + tests (definition of done)
make up       # Postgres + pgvector
make run      # API → http://127.0.0.1:8000/docs (from M0)
make ui       # testing screen → http://127.0.0.1:8501 (second terminal, API running)
```
The testing screen (`ui/`, Streamlit) is a simple tool for trying the system through its API with the dev tokens: browse regulations, run a task (question, gap check, change analysis, report) and approve or reject what it suggests. It is not the product UI (M10).

## Built with coding agents, deliberately
Spec-driven development with AI coding agents:
- [`AGENTS.md`](AGENTS.md) holds the protocol, commands, and 17 numbered invariants.
- [`docs/milestones/`](docs/milestones/README.md) holds specs with acceptance tests.
- [`docs/PROGRESS.md`](docs/PROGRESS.md) holds state between sessions.
- [`docs/DECISIONS.md`](docs/DECISIONS.md) holds the ADRs.
- `tests/architecture/` holds executable layering rules.
- `.claude/` holds slash commands and independent security and RAG-eval reviewer subagents.

Kickoff: [`docs/agents/KICKOFF_PROMPT.md`](docs/agents/KICKOFF_PROMPT.md).

## Docs
[Product brief](docs/PRODUCT_BRIEF.md) · [Requirements](docs/REQUIREMENTS.md) · [Data model](docs/DATA_MODEL.md) ·
[API](docs/API_CONTRACTS.md) · [Evaluation plan](docs/EVALUATION_PLAN.md) · [Threat model](docs/THREAT_MODEL.md) ·
[Security](docs/SECURITY_AND_PRIVACY.md) · [Roadmap](docs/IMPLEMENTATION_ROADMAP.md) · [Learning path](docs/LEARNING_PATH.md)

## Limitations
- Not legal advice. It doesn't certify compliance, and outputs are suggestions for qualified reviewers.
- Regulatory metadata (status, effective dates) is only as accurate as the curated manifest.
- No customer PII. Internal policies in this repo are fictional.
- Production use would need an institution-specific security, privacy, and model-risk assessment.
