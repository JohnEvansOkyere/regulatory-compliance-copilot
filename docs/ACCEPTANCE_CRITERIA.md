# Acceptance criteria (product level)

The product is demo-ready when every AC has at least one automated test or eval gate. Milestone acceptance tests (`M<n>-AT<k>`) map to these IDs.

| ID | Criterion | Milestone |
|---|---|---|
| AC-01 | The full supervisor + six-agent graph runs end to end with mock providers, pauses at HITL interrupts, and resumes after approval | M1 |
| AC-02 | Ingest regulatory instruments with versions, status, effective dates, and supersession/amendment links | M2 |
| AC-03 | Preserve the provision hierarchy, definitions, and cross-references with page and offset provenance | M2 |
| AC-04 | Retrieval returns only provisions visible to the caller and in force at the as-of date | M3 |
| AC-05 | Publish a retrieval ablation report with dataset hashes and configs | M3 |
| AC-06 | Answer regulatory questions with mechanically verified clause-level citations | M4 |
| AC-07 | Abstain when evidence is insufficient. Flag conflicts. Refuse to declare compliance | M4 |
| AC-08 | Handle multi-hop questions (definitions, cross-references, regulation vs internal policy) | M4 |
| AC-09 | Extract an obligation register with spans, verified by humans through a HITL interrupt | M5 |
| AC-10 | Produce a gap analysis with evidence on both sides, suggested risk and action, and human review of each finding | M6 |
| AC-11 | Detect obligation-level changes between versions, assess tenant policy impact, and draft tasks behind approval | M7 |
| AC-12 | Generate reports from approved data only, with every sentence traceable | M8 |
| AC-13 | Demonstrate prompt-injection resistance and zero unauthorised tool executions | M9 |
| AC-14 | Demonstrate tenant isolation in the application layer and in Postgres RLS | M3, M9 |
| AC-15 | Full run traces with cost and latency, and recovery after a crash mid-run | M1, M9 |
| AC-16 | Deliver the reviewer UI, MCP server, `make demo`, and a consolidated benchmark report | M10 |

## Demo narrative (3 minutes)
1. A compliance officer at the fictional *Akoma Microfinance* asks: "What are our customer due diligence obligations for mobile-money agents, as of today?" They get a cited answer, with the amended clause flagged.
2. They upload Akoma's KYC policy and run a gap analysis. The coverage matrix shows 3 high-risk gaps, each with the regulatory clause next to the missing or partial policy text. They accept two findings and edit one.
3. A new version of a directive is loaded. The Change Analyzer shows two tightened obligations, the affected policy sections, and draft remediation tasks. The officer approves the tasks.
4. They publish the gap report and open the run trace: every agent step, tool call, citation, cost, and approval.
