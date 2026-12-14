---
description: Verify, independently review, update progress docs, and report the milestone
---

1. Run `/verify`. If anything fails, stop and report.
2. Walk the active milestone spec's **Acceptance tests** list. For each ID, name the test that covers it and its result. Anything not covered is a gap. Don't mark the milestone complete.
3. From M1 onward, launch the `security-reviewer` subagent and, if retrieval/eval/LLM code changed, the `rag-eval-reviewer` subagent, in parallel. Give each the output of `git diff` (or `git diff <base>`) and the milestone spec path, **not** your own assessment. Fix confirmed findings, or list them as known gaps.
4. Update `docs/PROGRESS.md`: milestone status, date, the measured results you actually observed, known gaps, and the next milestone. Add ADRs to `docs/DECISIONS.md` for material choices.
5. The owner learns by following and asking, not by coding. Offer to run this milestone's *Demos to ask for* from `docs/LEARNING_PATH.md`, and remind them of its *You've got it when…* checklist. Explain in plain language, and don't tick items for them.
6. Output the report in the format from AGENTS.md §8. Suggest a commit message, but don't commit unless asked.
