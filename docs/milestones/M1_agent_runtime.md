# M1 — Agent runtime skeleton (full six-agent graph, end to end)

**Status:** not started · **Depends on:** M0 · **Implements:** FR-09, FR-10 (partial) · AC-01, AC-15 · ADR-004

## Goal
Build the **complete** multi-agent architecture from `docs/AGENTIC_DESIGN.md` as a running LangGraph system:
- the supervisor and all six agent nodes (typed stubs driven by a scripted mock LLM)
- the citation-verifier node
- the tool registry with per-agent allow-lists and injected context
- budgets
- all four HITL interrupts
- a Postgres checkpointer
- run persistence and traces
- the run and approval API

Every task type (`qa`, `gap_analysis`, `change_analysis`, `report`) runs start to finish with fixture data.
Later milestones replace stubs without changing the graph's shape.

## In scope
- **Dependencies:** `langgraph`, `langgraph-checkpoint-postgres`, `sqlalchemy`, `alembic`, `psycopg[binary]`.
- **`agents/state.py`**: `CaseState` and sub-models exactly as sketched in AGENTIC_DESIGN §3 (Pydantic v2), with a `GRAPH_VERSION` constant.
- **`config/agents.yaml`**: each agent's mode, allowed tools, budgets (steps, tokens, seconds), and prompt IDs. It's loaded and validated at startup, and unknown tools or agents fail fast.
- **`agents/tools/registry.py`**:
  - `@tool(name, read_only, min_role)` registration with typed args and results.
  - `invoke(agent, tool, args, ctx)` checks that the agent is allow-listed for the tool and that the role is sufficient.
  - `ctx` (tenant_id, principal, as_of, run_id) is **injected by the registry**. Tool argument schemas must not contain `tenant_id`/`principal` (tested).
  - Each call is recorded as an `AgentStep`. Refusals are audited.
  - M1 tools are stubs backed by fixtures in `tests/fixtures/`.
- **`agents/budgets.py`**: per-agent and per-run counters. When exceeded, the node returns a partial result with `status=escalated`.
- **`agents/nodes/*.py`**: supervisor, research, policy_analysis, gap_analysis (with `Send` fan-out over obligations), monitoring, reporting, and citation_verifier. Stubs call the LLM port through a **scripted mock** (deterministic responses keyed by node and input) and produce valid state updates.
- **`agents/hitl.py`**: `interrupt()` payloads for `review_obligations`, `review_findings`, `approve_tasks`, and `approve_publication`. Resuming validates the approver's role and SoD.
- **`agents/graph.py`**: `build_graph(deps) -> CompiledGraph` with edges as in AGENTIC_DESIGN §2. Export a Mermaid diagram of the compiled graph to `docs/generated/graph.md` (a test checks it's current).
- **Ports and adapters:**
  - `LLMProvider` (`generate_structured`, `tool_loop`) with a `ScriptedMockLLM`
  - `Checkpointer` (memory for unit tests, Postgres for integration)
- **Persistence:** Alembic `0001`: `agent_runs`, `agent_steps`, `approvals`, `audit_events` (append-only trigger).
- **API:** `POST /api/v1/runs` (dev-only generic launcher for the four task types), `GET /api/v1/runs/{id}`, `GET /api/v1/runs/{id}/events` (SSE), `GET /api/v1/approvals`, and `POST /api/v1/approvals/{id}` (resumes the graph).
- **Runner:** in-process async execution with no queue. Durability comes from the Postgres checkpointer, so runs survive a restart. Add a worker queue only if M9 measurements justify it (via an ADR).

## Out of scope
Real retrieval, real LLM calls, and corpus ingestion. Stubs only, but **shape-complete**.

## Acceptance tests
- **M1-AT1** Each task type runs end to end with the mock LLM and reaches its expected terminal state. The node trajectory matches the expected plan (graph tests in `tests/graph/`).
- **M1-AT2** `gap_analysis` fans out one Gap Analysis branch per obligation (3 fixture obligations → 3 branches) and reduces the results into `findings`.
- **M1-AT3** A run pauses at `review_findings` with status `awaiting_human`. `POST /approvals/{id}` by a `compliance_officer` resumes it to completion. An `analyst` gets 403.
- **M1-AT4** A scripted LLM that requests a tool outside the agent's allow-list → the call is refused, an audit event is written, and the run continues or escalates. It never executes.
- **M1-AT5** No tool's argument schema exposes `tenant_id` or `principal`. A scripted LLM trying to pass `tenant_id="tenant-b"` has no effect on the scope.
- **M1-AT6** An agent exceeding its step budget → `status=escalated` with a partial result, not an exception.
- **M1-AT7** *(integration)* Kill the runner after the first interrupt, restart, approve → the run resumes from the Postgres checkpoint with no duplicated steps.
- **M1-AT8** `GET /runs/{id}` lists every step with node, tool, model, prompt version, tokens, and latency, with no raw text (INV-12/15).
- **M1-AT9** Invalid structured output from the mock → one retry → the item is marked `needs_human_review` (INV-07).
- **M1-AT10** Architecture test: `langgraph` is imported only under `agents/`, and agents don't import vendor LLM SDKs or DB drivers.
- **M1-AT11** The generated graph diagram is current.

## Verify
`make check` · `make up && uv run alembic upgrade head && make test-integration` · `make run` and launch a `gap_analysis` run, approve it, and inspect the run.

## Demo checkpoint
The architecture is visible and works: launch a gap analysis, watch the SSE events through supervisor → policy → gap fan-out → interrupt, approve it, then open the trace.

## Pitfalls for agents
- Don't let stubs hide shape problems. Every state field later milestones need must exist now.
- Keep node functions pure (`state, deps → update`) so they can be unit-tested without the graph.
- Don't put business logic in nodes. Nodes call services or tools. Services come in later milestones.
