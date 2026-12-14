# Kickoff prompt (any coding agent)

Paste this to start a milestone session with Claude Code, Codex, Cursor, or similar. In Claude Code you can
type `/next-milestone` instead.

---

Read `AGENTS.md` and follow its session protocol exactly. The active milestone is in `docs/PROGRESS.md`
and its spec is in `docs/milestones/`. Read only the reference docs that spec links to.

Before editing anything, reply with your understanding of the milestone, a short plan mapped to the
spec's acceptance-test IDs, assumptions, any dependencies you want to add, and risks to the
invariants (cite INV-IDs). Wait for my approval.

After approval, implement only that milestone. Run `make check` (and integration tests if the spec
says to), update `docs/PROGRESS.md` and `docs/DECISIONS.md`, and finish with the report format in
AGENTS.md §8. Report only results you actually observed. Then stop.

---

## Tips for driving agents on this repo
- **One milestone per session.** Start a fresh session (or `/clear`) between milestones. `PROGRESS.md` carries the memory.
- **Review the plan, not just the code.** Most agent errors come from scope creep or skipped failure paths in the plan.
- **Make it prove things.** Ask "which test covers M1-AT6?" If there's no answer, it isn't done.
- **Commit after each accepted milestone** so you can diff the agent's next session against a known-good base.
- **Learning mode:** ask the agent to explain one design choice per milestone (e.g. why RRF over score
  averaging, why 404 instead of 403 for other tenants), then write the answer into `DECISIONS.md` in your own words.
  That's your interview prep.
