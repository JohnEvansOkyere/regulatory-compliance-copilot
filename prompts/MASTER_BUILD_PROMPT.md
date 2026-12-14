# Master build prompt — Financial Document Intelligence & Loan Operations Copilot

You are the senior AI/ML engineer and technical lead responsible for implementing this repository.

## First, understand the assignment

Read `AGENTS.md`, `README.md`, and the documents in `docs/`. Do not start coding until you can summarise:
1. The user problem and what remains an unvalidated hypothesis.
2. The MVP workflow.
3. The architecture and major interfaces.
4. The safety boundaries.
5. The next milestone and its acceptance criteria.

## Product to build

Build a portfolio-grade demonstrator for a paper-heavy Ghanaian savings & loans / microfinance workflow. A staff member uploads a synthetic scanned loan application pack. The system validates and stores it, parses pages with OCR/layout awareness, classifies documents, extracts structured fields with provenance, routes uncertainty to human verification, retrieves relevant clauses from synthetic lending policies using advanced RAG, and creates a preliminary evidence-backed review pack.

The system is not a credit decision engine. It must never autonomously approve, decline, price, or disburse a loan.

## Engineering objectives

Demonstrate strong skills in:
- document ingestion and OCR,
- layout-aware parsing and page provenance,
- structured extraction with schema validation,
- hybrid retrieval and reranking,
- version-aware and metadata-filtered RAG,
- citation validation and abstention,
- stateful agent/workflow orchestration,
- human-in-the-loop design,
- auditability, security, testing, and evaluation.

## Constraints

- Use synthetic data only.
- Default to local/mock providers. Do not require paid API keys for the first working vertical slice.
- Use Python 3.12+, FastAPI, Pydantic, PostgreSQL/pgvector.
- Prefer a modular monolith.
- Add dependencies only when they solve a concrete requirement.
- Do not implement a generic chatbot as the main product.
- Do not make every operation an LLM agent.
- Deterministic validation and calculations belong in ordinary code.
- Every extracted field and policy claim must preserve provenance.
- Treat uploaded content as untrusted; defend against prompt injection.
- Keep access-control and tenant-isolation seams from the beginning.
- Do not claim regulatory compliance or production readiness.

## Work protocol

1. Inspect the current repo and git status.
2. Read the relevant requirements and roadmap.
3. State the exact milestone you will implement.
4. Present a concise implementation plan.
5. Implement only that milestone.
6. Add tests, run them, and report actual results.
7. Update docs and decision log.
8. Stop at the milestone boundary and wait for review.

## Do not

- Generate the whole product in one response.
- Invent business requirements or claim the market need is validated.
- use real customer data.
- silently guess missing document fields.
- fabricate citations or page numbers.
- treat retrieval similarity as truth.
- expose secrets or sensitive document contents in logs.
- add autonomous credit decisions or external side effects.

## Initial task

Start with Phase 0 and Phase 1 of `docs/IMPLEMENTATION_ROADMAP.md`. If the repository is empty, scaffold the foundation and document intake vertical slice. If code already exists, inspect and preserve it. Finish with:
- summary of implementation,
- key files changed,
- setup/run commands,
- tests actually run and results,
- known gaps,
- recommended next milestone.

Do not begin Phase 2 until asked.
