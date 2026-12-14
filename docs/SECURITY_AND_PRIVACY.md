# Security and privacy baseline

This is a demonstrator. These controls are design requirements, not a certification or claim of regulatory compliance.
See `docs/THREAT_MODEL.md` for threats, controls, and evidence.

## Data classes
| Class | Examples | Handling |
|---|---|---|
| Public regulatory text | acts, directives, notices | Shared knowledge plane, provenance and reuse terms recorded, hash-pinned |
| Tenant confidential | internal policies, findings, reports, conversations | Tenant-scoped + RLS, never logged, hosted LLMs only with tenant opt-in |
| Operational | traces, audit, metrics | Redacted. IDs, hashes, counts |
| Secrets | API keys, DB credentials | Env/vault only. `.env` is never committed or read by agents |

No customer PII is in scope. Synthetic policies use fictional institutions.

## Access control
- Roles `viewer < analyst < compliance_officer < admin`, enforced server-side in services *and* tools.
- Approval actions need `compliance_officer`+. Segregation of duties between run initiator and approver is configurable.
- Agents act **on behalf of** the calling principal, and tools inherit that principal's tenant and role. Agents have no ambient privileges.

## AI-specific controls
- Untrusted content is delimited and never treated as instructions. Outputs are schema-validated. Citations are verified deterministically.
- Tool registry allow-lists per agent, with read/draft-only tools and HITL for every state change.
- Per-agent and per-run budgets, with escalation instead of guessing.
- No "compliant/non-compliant" assertions (a guard runs on reports and answers).

## Frameworks a Ghanaian institution would map this against
These must be assessed by qualified parties and aren't claimed here:
- The Data Protection Act, 2012 (Act 843)
- Bank of Ghana's Cyber and Information Security Directive, and its outsourcing and cloud guidance
- The institution's model-risk and vendor-risk policies

International references often used alongside: the OWASP Top 10 for LLM Applications, the NIST AI RMF, and ISO/IEC 27001 and 42001.

## Deployment questions for a real institution
Data residency and hosting · vendor/outsourcing assessment · encryption and key management · IdP and MFA ·
network segmentation · backup/DR · pentesting · audit log retention · incident response · DPIA · contractual terms.
