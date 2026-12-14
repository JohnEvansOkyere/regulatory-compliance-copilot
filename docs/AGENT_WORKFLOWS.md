# Agent workflows

## Workflow A: Document intake and review preparation
State sequence:
received -> validated -> parsing -> classified -> extracted -> validation_pending -> human_verification -> ready_for_policy_review -> review_pack_ready

Failure states:
rejected, needs_manual_processing, failed_retryable, failed_terminal.

## Workflow B: Policy question
1. Validate caller access.
2. Determine policy query intent and as-of date.
3. Retrieve applicable approved policy versions.
4. Rerank evidence.
5. Draft answer with citations.
6. Validate citations and evidence coverage.
7. Abstain if insufficient or conflicting.
8. Persist redacted trace.

## Workflow C: Preliminary loan-pack review
1. Load verified case facts.
2. Check required-document checklist using deterministic rules.
3. Retrieve relevant policy sections.
4. Compare facts against policy requirements.
5. Generate potential issues with evidence and uncertainty.
6. Produce review pack for authorised human.
7. Human records disposition and rationale.

## Agent boundaries
Agents may:
- classify a request,
- select retrieval tools,
- request missing context,
- summarise retrieved evidence,
- prepare draft review notes.

Agents may not:
- approve/decline a loan,
- calculate affordability without deterministic validated formulas and approved data,
- alter source documents,
- change core banking records,
- send messages to customers,
- execute payments or disbursements,
- bypass role permissions.

## Why use an agent framework?
Use LangGraph or an equivalent only when state, branching, retries, checkpoints, and human interrupts justify it. A simple deterministic service pipeline is preferred for straightforward tasks. Do not make every function an agent.
