# Agentic design: supervisor + six-agent runtime

The complete multi-agent system is designed here up front and **wired end to end in M1** with typed stub
nodes. Later milestones replace stubs with real implementations. Each replacement must pass its own eval
before merge. The architecture is fixed early, and capability is added under measurement.

## 1. Design principles
1. **Authority boundary (INV-01, INV-11).** Agents read, retrieve, analyse, and draft. Humans approve. Every state-changing step is a LangGraph `interrupt()` that waits for a principal with the required role.
2. **Explicit, typed state.** All agents communicate through one Pydantic `CaseState`. There are no free-text hand-offs between agents.
3. **The right tool for each step.** Every node declares a `mode`:
   - `agentic`: an LLM loop that chooses tools, for open-ended steps.
   - `workflow`: deterministic code with bounded LLM calls, for known procedures.
   - `deterministic`: no LLM.

   Changing a node's mode requires an ADR backed by eval evidence. This keeps the system auditable and cost-bounded, and it's a deliberate design decision, not a shortcut.
4. **Least-privilege tools (INV-10).** A tool registry enforces per-agent allow-lists. `tenant_id`, role, and `as_of` are **injected from the run context**. The LLM can never supply or override them.
5. **Budgets and escalation.** Each agent has step, token, and wall-clock budgets. When a budget is exceeded, the agent returns a partial result marked `escalated`, never a guess.
6. **Observable and resumable (INV-12).** A Postgres checkpointer persists every super-step. Runs survive restarts, can be inspected via `/api/v1/runs/{id}`, and can be replayed in evals.

## 2. Graph

```mermaid
flowchart TB
  START((start)) --> SUP{Supervisor}
  SUP -->|qa| RRA[Regulatory Research Agent]
  SUP -->|gap_analysis| PAA[Policy Analysis Agent]
  SUP -->|change_analysis| RMA[Regulatory Monitoring Agent]
  RRA --> CV[[Citation verifier · deterministic]]
  CV --> SUP
  PAA --> GAA[Gap Analysis Agent]
  RRA -. obligations in scope .-> GAA
  GAA --> HF{{HITL: review findings}}
  RMA --> HT{{HITL: approve changes & draft tasks}}
  HF --> SUP
  HT --> SUP
  SUP -->|report requested| REP[Reporting Agent]
  REP --> HR{{HITL: approve publication}}
  HR --> SUP
  SUP -->|done / abstain / escalate| END((end))
```

For `gap_analysis`, Research first scopes the in-scope obligations (the dotted edge) and returns through the
citation verifier to the supervisor, which then starts Policy Analysis (ADR-011). The compiled graph is
exported to `docs/generated/graph.md` (`make graph`).

Gap analysis fans out **per obligation** with LangGraph `Send` (map-reduce), so each obligation is assessed
independently, in parallel, and with isolated failures.

## 3. `CaseState` (sketch: the schema is frozen at M1 and changes need an ADR)

```python
class CaseState(BaseModel):
    run_id: UUID
    tenant_id: str
    principal: PrincipalRef  # injected, read-only
    task_type: Literal["qa", "gap_analysis", "change_analysis", "report"]
    request: TaskRequest  # question | policy_id + scope | version pair
    as_of: date
    plan: list[PlanStep]  # supervisor's step plan (template or LLM-decomposed)
    conversation: list[Turn]  # multi-turn QA context (condensed beyond N turns when prompted)
    sub_questions: list[str]  # M4 (ADR-025): self-contained question(s) research must answer
    evidence: list[EvidenceItem]  # provisions with provenance and retrieval trace IDs
    obligations: list[ObligationRef]  # in-scope obligations (verified or suggested)
    policy_segments: list[PolicySegmentRef]
    findings: list[
        GapFinding
    ]  # coverage, evidence both sides, suggested risk/action, review_status
    changes: list[ObligationChange]
    draft_tasks: list[RemediationTaskDraft]
    answer: AnswerDraft | None
    report: ReportDraft | None
    approvals: list[ApprovalRecord]  # results of HITL interrupts
    budget: BudgetUsage  # steps, tokens, cost, elapsed per agent
    status: Literal["running", "awaiting_human", "completed", "abstained", "escalated", "failed"]
    errors: list[SafeError]
```

## 4. Agent contracts

| Agent | Mode | Responsibility | Allowed tools | Output → state | Budget (initial) |
|---|---|---|---|---|---|
| **Supervisor** | workflow (+ up to 3 validated LLM calls for `qa`: follow-up rewriting, intent, decomposition) | Refuse compliance verdicts (code, before and after every LLM call), classify the request, select a plan template, decompose multi-part questions, route, decide completion | none: its LLM calls are prompts, not tools (ADR-025) | `plan`, `sub_questions`, routing, `status` | 10 steps/run, 12k tokens |
| **Regulatory Research Agent** | **agentic** (corrective retrieval loop) | Find applicable provisions as of a date, follow definitions and cross-references, gather sufficient evidence, draft a cited answer | `search_provisions`, `get_provision`, `get_ancestors`, `get_definition`, `follow_cross_reference`, `list_obligations`, `search_policy` (tenant) | `evidence`, `answer` | 6 tool iterations (shared by all search rounds), 40 steps, 60k tokens (ADR-027) |
| **Policy Analysis Agent** | workflow | Segment an internal policy into statements, tag topics, and retrieve candidate policy spans for each obligation | `get_policy`, `search_policy`, `get_policy_section` | `policy_segments` | 1 pass + 20k tokens |
| **Gap Analysis Agent** | workflow, fanned out per obligation | Judge coverage (`covered/partial/missing/unclear`) with evidence from both sides. Compare thresholds and deadlines **deterministically**. Assign suggested risk from a rule matrix | `get_obligation`, `search_policy`, `compare_thresholds` | `findings` | 3k tokens per obligation |
| **Regulatory Monitoring Agent** | workflow | Detect new or changed instruments, diff provisions (deterministic alignment + LLM change classification), diff obligations, find affected policies, draft tasks | `check_sources`, `diff_versions`, `diff_obligations`, `search_policy`, `get_policy_section` | `changes`, `draft_tasks` | 40k tokens/run |
| **Reporting Agent** | workflow | Assemble the report from **approved** state only, using templates for structure and an LLM for the executive summary, where every sentence must reference finding or citation IDs. Run the decision-language guard | `render_report` | `report` | 15k tokens |

The **citation verifier** is a deterministic node, not an agent. It removes any claim whose quote isn't a
substring of the cited provision, in the right version, in force on `as_of`. If no claim survives, the result is `abstained`.

## 5. Agentic patterns implemented (where and why)
| Pattern | Where | Why it earns its place |
|---|---|---|
| Routing | Supervisor | Different tasks need different graphs. Explicit routing is testable |
| Query decomposition / multi-hop | Supervisor + Research | Compliance questions span instruments, definitions, and cross-references |
| Corrective RAG (grade → rewrite → re-retrieve) | Research | Wording in regulations often differs from how users ask (lexical gap). The grader decides when evidence is sufficient |
| Tool use with typed schemas | All agents | Deterministic capabilities (as-of resolution, threshold comparison) stay out of the LLM |
| Map-reduce (`Send`) | Gap Analysis | Per-obligation isolation, parallelism, and per-item evals |
| Reflection / self-check | Research (claim-evidence check before the verifier) | Cheap first pass. The deterministic verifier is the real gate |
| Human-in-the-loop interrupts | Findings, tasks, obligations, publication | The authority boundary is enforced in the graph |
| Durable execution | Postgres checkpointer | Long gap analyses survive crashes, and HITL can wait days |

## 6. Human-in-the-loop checkpoints
| Interrupt | Trigger | Required role | Effect of approval |
|---|---|---|---|
| `review_obligations` | Obligation extraction for a new instrument version | compliance_officer | Obligations move to `verified` in the register |
| `review_findings` | Gap analysis completed | compliance_officer | Findings are accepted, edited (with reason), or rejected |
| `approve_tasks` | Change analysis drafted tasks | compliance_officer | Tasks are created and assigned (internally only, no external messaging) |
| `approve_publication` | Report drafted | compliance_officer | Report is frozen, versioned, and exportable |

The same principal can't both run an analysis and approve its findings when segregation of duties (SoD) is enabled.

## 7. Failure handling
- Invalid LLM output → one retry with the validation error → the node marks the item `needs_human_review` (INV-07).
- Tool error → bounded retry with jitter → `SafeError` in state, and the supervisor decides whether to continue partially or escalate.
- Budget exceeded → partial result with `status=escalated` and an explanation.
- Injection detected (heuristics + output schema violations + out-of-allow-list tool attempts) → the attempt is audited and the node continues without the tainted content (for corpus text: the verifier refuses any quote from the planted sentence onwards, `services/injection.py`).

## 8. Evaluation per agent (see `docs/EVALUATION_PLAN.md`)
| Component | Primary metrics |
|---|---|
| Supervisor | intent/routing accuracy, decomposition quality, steps per task |
| Research | recall@k of gold provisions, citation precision/recall, faithfulness, abstention P/R, iterations used |
| Obligation extraction | obligation P/R/F1 against gold, field accuracy (actor/modality/deadline), span accuracy |
| Policy Analysis | recall of gold policy spans per obligation |
| Gap Analysis | coverage classification macro-F1, **planted-gap recall** (hard target), false-gap rate |
| Monitoring | provision-change P/R, obligation-change classification accuracy, impacted-policy recall |
| Reporting | % of sentences traceable to a finding or citation (must be 100%), decision-language violations = 0 |
| Whole graph | task success, cost/run, p50/p95 latency, unauthorised tool attempts = 0, cross-tenant leakage = 0 |
