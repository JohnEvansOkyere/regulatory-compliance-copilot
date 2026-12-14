# Security and privacy baseline

This is a local engineering demonstrator. These controls are design requirements, not a certification or claim of regulatory compliance.

## Data safety
- Use synthetic data only.
- Do not place real customer files, credentials, or internal bank policies in the repo or model-provider prompts.
- Separate original files, extracted text, embeddings, and logs.
- Define retention and deletion behavior before any real pilot.
- Redact sensitive fields from logs and traces.
- Avoid external LLM calls by default; use mock/local adapters.

## Access control
- Add tenant_id to all relevant records.
- Enforce role-based access in service layer and database queries.
- Test cross-tenant access denial.
- Keep document-level access scope in retrieval filters.
- Never rely on frontend-only permissions.

## AI-specific risks
- Treat uploaded document text as untrusted data, never instructions.
- Defend against prompt injection in retrieved content.
- Validate structured output.
- Validate citations against retrieved source spans.
- Detect conflicts and stale policy versions.
- Rate-limit expensive endpoints and uploads.
- Use allow-listed tools and least privilege.
- Human approval required for consequential actions.

## Deployment questions for a real institution
- Data residency and hosting constraints
- Outsourcing/vendor risk assessment
- Encryption and key management
- Identity provider and MFA
- Network segmentation and private connectivity
- Backup, disaster recovery, and business continuity
- Penetration testing and vulnerability management
- Audit log retention and access
- Incident response and breach notification
- Data protection impact assessment and contractual terms

Do not claim that this project meets Bank of Ghana or Data Protection Commission requirements without a formal, current assessment by qualified parties.
