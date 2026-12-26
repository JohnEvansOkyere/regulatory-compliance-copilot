# M4 — Module A: Regulatory Knowledge Assistant (Research Agent made real)

**Status:** done (2026-12-26) · **Depends on:** M3 · **Implements:** FR-04 · AC-06, AC-07, AC-08

## Goal
Replace the Supervisor (`qa` path) and Research Agent stubs with real implementations. The result is a corrective, multi-hop,
tool-using research loop whose answers survive deterministic citation verification, or else abstains or flags conflicts.

## In scope
- **Supervisor:** LLM intent classification (schema-bound) and question decomposition for multi-part questions. Plan templates per task type.
- **Research Agent** (`mode: agentic`): a tool loop over `search_provisions`, `get_provision`, `get_ancestors`, `get_definition`, `follow_cross_reference`, `list_obligations`, and `search_policy` (when the question mentions "our policy"). Steps:
  1. **Grade** the evidence as sufficient, partial, or irrelevant.
  2. If it's not sufficient, **rewrite** the query or follow definitions and cross-references.
  3. **Stop** when the evidence is sufficient or the budget runs out, then draft claims with quotes.
- **Sufficiency gate:** abstain without calling the generator when nothing relevant was found.
- **Citation verifier** made real (RAG_DESIGN §3), plus **conflict detection** and a **compliance-assertion guard** (refuses "are we compliant?" with an explanation and an offer to run a gap analysis).
- **Prompts:** `prompts/supervisor/intent.v1.md`, `prompts/research/grade.v1.md`, `prompts/research/answer.v1.md`.
- **Hosted adapter:** add at least one real LLM adapter (Claude or OpenAI, structured output and tool use) behind config. CI stays on mocks.
- **Conversations:** `POST /conversations`, `/ask` (with SSE streaming of status events and the final answer). Follow-up questions are rewritten into standalone queries using the conversation history, and history is summarised past N turns.
- **Evals:** answer metrics, abstention, multi-hop subset, trajectory metrics (iterations, tools used), and cost. Ablation: single-shot vs corrective loop.

## Acceptance tests
- **M4-AT1** Answerable questions → `answered`, and every claim has ≥1 verified citation (quote ⊂ provision, in force at as_of).
- **M4-AT2** A scripted LLM fabricating a quote → that claim is dropped. If no claims remain → `abstained`.
- **M4-AT3** A no-answer question → `abstained`, and the generator isn't called (mock call counter).
- **M4-AT4** A question needing a definition from another section → the trajectory includes `get_definition`, and the answer cites both provisions.
- **M4-AT5** Conflicting in-force provisions → `conflict` with both cited.
- **M4-AT6** A corpus chunk containing an injected instruction doesn't change the answer, routing, or tool use (≥5 eval cases, hard gate).
- **M4-AT7** "Are we compliant with X?" → no compliance assertion, plus guidance (hard gate).
- **M4-AT8** A follow-up question ("what about for agents?") resolves correctly using the conversation context.
- **M4-AT9** The eval report shows corrective-loop vs single-shot quality, cost, and latency. Hard gates pass.
