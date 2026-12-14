---
description: Load project state and the active milestone spec, then propose a plan (no edits)
---

1. Read `docs/PROGRESS.md` and identify the active milestone. If $ARGUMENTS names a milestone (e.g. `M2`), use that instead, but warn if its dependencies aren't complete.
2. Read that spec in `docs/milestones/`, plus only the reference docs it links to.
3. Run `git status` and `git log --oneline -5`. Summarise any uncommitted work. Don't touch it.
4. Reply with:
   - **Understanding**: the milestone goal in 2–3 sentences.
   - **Plan**: files to create/change, and acceptance-test IDs each step satisfies.
   - **Assumptions / open questions**: anything ambiguous, with the safest reversible default you'd choose.
   - **Dependencies to add**: with a one-line justification each.
   - **Risks**: what could break invariants (cite INV-IDs).
5. Don't edit files. Wait for approval.
