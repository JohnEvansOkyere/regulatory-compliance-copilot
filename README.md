# Financial Document Intelligence & Loan Operations Copilot

A portfolio-grade RAG and agentic AI engineering project for exploring how a Ghanaian savings & loans company, microfinance institution, or rural bank could turn paper-heavy loan operations into searchable, structured, evidence-backed workflows.

> **Build principle:** This is an engineering demonstrator, not a production banking system. Use synthetic or public documents only. Never upload real customer records, identity documents, account details, or confidential institutional policies to this project.

## Product thesis

Staff receive paper loan applications and supporting documents. The system digitises and classifies those documents, extracts structured information, checks completeness, retrieves relevant policy evidence, and prepares a traceable review pack for a human loan officer.

It must not autonomously approve, decline, price, or disburse loans.

## What makes this a serious RAG project?

- OCR and layout-aware document ingestion, including imperfect scans.
- Document classification and schema-constrained extraction.
- Hybrid retrieval (keyword + dense vector), metadata filtering, reranking, and parent/child retrieval.
- Citation-grounded answers with source spans and page references.
- Version-aware policy retrieval and conflict handling.
- Workflow orchestration with explicit state, retries, and human approval gates.
- Evaluation datasets for retrieval, extraction, citations, groundedness, and workflow reliability.
- Security controls, audit events, observability, and reproducible experiments.

## Initial scope (MVP)

1. Ingest PDF/image files through an API and local demo interface.
2. OCR and extract text with page-level provenance.
3. Classify documents into a small, configurable taxonomy.
4. Extract fields from a **synthetic** loan application into validated JSON.
5. Detect missing/low-confidence fields and request human verification.
6. Ingest sample lending policies and retrieve relevant clauses.
7. Generate a preliminary evidence-backed review pack.
8. Show source document, page, extracted value, confidence, and policy citation.
9. Record human review outcomes and an append-only audit trail.

Out of scope for MVP:
- Live core-banking integrations.
- Real customer data or production deployment.
- Credit scoring or automated credit decisions.
- AML transaction monitoring or fraud detection.
- Automatic customer communications, approvals, or disbursements.
- Claims of regulatory compliance or production readiness.

## Suggested stack

Choose stable versions at implementation time and record them in lockfiles.

- Python 3.12+
- FastAPI + Pydantic
- PostgreSQL with pgvector (or Qdrant if justified)
- Redis + Celery/RQ only when asynchronous workload requires it
- Docling or another layout-aware parser; OCR fallback such as Tesseract/PaddleOCR
- Sentence-transformers or a configurable embedding API
- BM25 keyword retrieval + dense retrieval + reranker
- LangGraph only where explicit stateful multi-step orchestration adds value
- pytest, Ruff, mypy/pyright, Docker Compose
- Minimal frontend (Next.js) only after the backend pipeline works

Do not add infrastructure merely to make the architecture look sophisticated. Start with a modular monolith and clear interfaces.

## Repository map

```text
.
├── AGENTS.md
├── CLAUDE.md
├── README.md
├── .env.example
├── pyproject.toml
├── docker-compose.yml
├── docs/
│   ├── PRODUCT_BRIEF.md
│   ├── REQUIREMENTS.md
│   ├── ARCHITECTURE.md
│   ├── DATA_MODEL.md
│   ├── RAG_DESIGN.md
│   ├── DOCUMENT_INGESTION.md
│   ├── AGENT_WORKFLOWS.md
│   ├── SECURITY_AND_PRIVACY.md
│   ├── EVALUATION_PLAN.md
│   ├── API_CONTRACTS.md
│   ├── IMPLEMENTATION_ROADMAP.md
│   ├── DECISIONS.md
│   └── ACCEPTANCE_CRITERIA.md
├── prompts/
│   ├── MASTER_BUILD_PROMPT.md
│   ├── CLAUDE_START_PROMPT.md
│   └── CODEX_START_PROMPT.md
├── evals/
│   ├── README.md
│   └── dataset_schema.json
├── data/
│   ├── README.md
│   ├── samples/
│   └── synthetic/
└── src/
    └── financial_docs_copilot/
```

## How to start

1. Create a Git repository and extract this starter pack into its root.
2. Open the repository in Claude Code or Codex.
3. Give the agent the relevant start prompt in `prompts/`.
4. Ask it to inspect `AGENTS.md`, `CLAUDE.md`, and the docs before editing.
5. Build in milestones. Do not ask it to generate the entire application in one pass.
6. Commit after each accepted milestone and keep `docs/DECISIONS.md` updated.

## Definition of a good demo

A reviewer can upload a deliberately imperfect synthetic loan pack, see what OCR extracted, correct uncertain fields, ask a policy question, inspect citations down to page/section, and generate a review pack that clearly distinguishes:
- extracted facts,
- missing information,
- policy evidence,
- model-generated interpretation,
- unresolved questions,
- and human decisions.
