Read `AGENTS.md` and `CLAUDE.md` first, then read `prompts/MASTER_BUILD_PROMPT.md` and `docs/IMPLEMENTATION_ROADMAP.md`.

Act as the senior AI/ML engineer for this project. Follow the master prompt and repository rules exactly.

Begin with Phase 0 and Phase 1 only. First inspect the repository and git status, then give me a short plan. Implement the smallest complete document-intake vertical slice: FastAPI app, configuration, logging, health endpoint, upload validation, file hashing, local storage adapter, document/job models, status endpoint, and tests.

Use mock/local defaults. Do not implement OCR, RAG, agents, or frontend yet. Do not overwrite existing work. Run tests and lint checks, update documentation, and stop for my review. Report actual test results and limitations; do not claim anything you did not verify.
