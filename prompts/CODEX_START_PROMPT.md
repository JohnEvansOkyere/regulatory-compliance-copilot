Read `AGENTS.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/REQUIREMENTS.md`, and `docs/IMPLEMENTATION_ROADMAP.md`.

You are implementing this repository as a pragmatic senior Python/AI engineer. Follow `AGENTS.md` as the source of truth and use `prompts/MASTER_BUILD_PROMPT.md` for the product intent and constraints.

Task: implement Phase 0 and Phase 1 only. Inspect the existing files and git diff first. Then create the minimal working FastAPI foundation and document-intake vertical slice with typed domain models, settings, structured logging, health endpoint, safe upload validation, SHA-256 fingerprinting, idempotent job creation, local storage adapter, document/job status endpoint, and automated tests.

Do not add OCR, embeddings, vector search, LangGraph, or frontend yet. Default to local/mock mode and avoid secrets. Preserve existing work. Run the test suite and lint/type checks available in the repository. Update docs and `.env.example` as needed. Stop after this milestone and report changed files, commands run, real results, limitations, and next recommended step.
