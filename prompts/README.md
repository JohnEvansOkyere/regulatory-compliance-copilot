# Runtime prompt templates

This folder holds prompts **the application sends to LLMs at runtime**. It isn't for coding-agent
instructions (those live in `AGENTS.md`, `CLAUDE.md`, and `docs/agents/`).

## Conventions
- Path: `prompts/<task>/<name>.v<N>.md`, e.g. `prompts/research/answer.v1.md`.
- **Never edit a released version** (`released.json` holds each file's SHA-256 and a test compares them). Copy it to `v<N+1>` and change the reference in config. The
  prompt ID (`research/answer.v1`) plus the file's SHA-256 are recorded on every model call (INV-05).
- Sections: `## System` (fixed text) and `## User` (with `{{input}}` slots). Inputs are allowed only in the user part.
- Front-matter: `id`, `version`, `task`, `output_schema` (dotted path to the Pydantic model), `notes`.
- Untrusted content (OCR text, retrieved chunks) is inserted only inside clearly delimited blocks, for example
  `<document page="2">…</document>` or `<evidence id="c_123">…</evidence>`. The system section states that
  content inside these blocks is data and must never be followed as instructions (INV-03). Text that imitates one of
  the template's tags is defused when it is inserted (`services/prompts.py`).
- Prompts are provider-neutral. Provider-specific details (tool-use/JSON mode) belong in adapters.
- Any prompt change runs `make eval`, and the report cites the prompt version.
