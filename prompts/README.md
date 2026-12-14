# Runtime prompt templates

This folder holds prompts **the application sends to LLMs at runtime**. It isn't for coding-agent
instructions (those live in `AGENTS.md`, `CLAUDE.md`, and `docs/agents/`).

## Conventions
- Path: `prompts/<task>/<name>.v<N>.md`, e.g. `prompts/research/answer.v1.md`.
- **Never edit a released version.** Copy it to `v<N+1>` and change the reference in config. The
  prompt ID (`research/answer.v1`) plus the file's SHA-256 are recorded on every model call (INV-05).
- Front-matter: `id`, `task`, `output_schema` (dotted path to the Pydantic model), `notes`.
- Untrusted content (OCR text, retrieved chunks) is inserted only inside clearly delimited blocks, for example
  `<document page="2">…</document>` or `<evidence id="c_123">…</evidence>`. The system section states that
  content inside these blocks is data and must never be followed as instructions (INV-03).
- Prompts are provider-neutral. Provider-specific details (tool-use/JSON mode) belong in adapters.
- Any prompt change runs `make eval`, and the report cites the prompt version.
