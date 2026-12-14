# Claude Code project guide

Read `AGENTS.md` first. It contains the mandatory repository-wide instructions.

Then read:
- `README.md`
- `docs/PRODUCT_BRIEF.md`
- `docs/REQUIREMENTS.md`
- `docs/ARCHITECTURE.md`
- `docs/IMPLEMENTATION_ROADMAP.md`

## How to work in this repository

- Act as a senior AI/ML engineer and pragmatic technical lead.
- Work in small, reviewable milestones. Do not scaffold every layer at once.
- Before implementation, summarise your understanding, list assumptions, and propose a plan.
- Prefer a working end-to-end vertical slice to disconnected abstractions.
- Explain important design choices in terms of reliability, retrieval quality, security, cost, and maintainability.
- Use local/mock implementations when external API credentials are absent.
- Keep Claude-specific prompts in `prompts/` and shared behavior in application code.
- Do not assume that Claude is the only model provider. Implement a provider interface.
- Do not expose chain-of-thought. Provide concise decision summaries, evidence, and logs instead.

## First task

Execute Phase 0 and Phase 1 from `docs/IMPLEMENTATION_ROADMAP.md` only:
1. Inspect repository and report baseline.
2. Create the minimal project skeleton, configuration, health endpoint, logging, and tests.
3. Add a document ingestion domain model and storage interfaces, but do not implement the entire RAG stack yet.
4. Ensure the app runs locally using documented commands.
5. Stop and report what is complete, what is tested, and the next milestone.

Do not proceed to later phases without a new instruction.
