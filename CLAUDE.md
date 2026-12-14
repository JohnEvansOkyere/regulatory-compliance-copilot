# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- Your current task comes from `docs/PROGRESS.md` and the active spec in `docs/milestones/`, not from this file.
- Slash commands in this repo:
  - `/next-milestone`: load progress plus the active spec, then propose a plan. Don't edit yet.
  - `/verify`: run the definition-of-done gate and summarise the real results.
  - `/close-milestone`: verify, run independent reviews, update PROGRESS/DECISIONS, and report.
- Subagents in `.claude/agents/`:
  - `security-reviewer`: checks a diff against INV-01…INV-17 and `docs/THREAT_MODEL.md` (tenant scope, tool allow-lists, HITL, injection).
  - `rag-eval-reviewer`: checks retrieval, citation, and eval changes for leakage and false claims.
  Use them before closing any milestone from M1 onward. They get only the diff and the specs, not your conclusions.
- Agent-runtime work (M1, M4–M8) must follow `docs/AGENTIC_DESIGN.md` exactly. Changing `CaseState`, adding or removing agents, or changing a node's mode needs an ADR.
- Use plan mode for any milestone kickoff. Keep plans short: files, tests, risks.
- Don't expose chain-of-thought in code, logs, or API responses. Give decision summaries and evidence instead.
- `.claude/settings.json` blocks reading `.env`. Use `.env.example` to learn configuration.
