# Product brief

## Working name
Financial Document Intelligence & Loan Operations Copilot (FDI-LOC).

## Problem hypothesis
In paper-heavy financial institutions, loan operations staff may spend significant time locating, checking, re-keying, and comparing information across physical application packs, scanned records, and policy documents. The frequency and cost of this problem are not yet validated.

## Intended users
- Loan officers
- Credit analysts
- Branch operations staff
- Credit administration
- Compliance and internal audit reviewers (later scope)

## Primary user outcome
Turn an incoming loan application pack into a traceable preliminary review pack faster, while keeping all decisions with authorised staff.

## Core workflow
1. Staff uploads a scan or PDF of a synthetic loan pack.
2. System creates an ingestion job and records file provenance.
3. OCR/layout parser extracts page-level text and layout.
4. Classifier predicts document types and confidence.
5. Extractor produces schema-validated fields with source page/region.
6. Validation identifies missing, inconsistent, or low-confidence values.
7. Human reviewer corrects or confirms extracted values.
8. RAG retrieves relevant lending-policy clauses using hybrid search and reranking.
9. A workflow composes an evidence-backed review pack.
10. Authorised human reviewer records a decision outside the AI's authority; system logs the review event.

## Differentiation hypothesis
Not another generic document chatbot. The differentiator is the operational pipeline: physical-to-digital intake, document completeness, structured extraction, policy-grounded checks, exception handling, and auditability.

## Validation questions
- How many physical loan packs are received weekly/monthly?
- Which document types appear in a typical pack?
- How long does intake, completeness checking, and policy review take today?
- What proportion of packs are incomplete or require rework?
- Are documents scanned already, and where are they stored?
- Which loan management/core banking system is used?
- What does Microsoft 365 Copilot currently do, and what is outside its configured scope?
- What security, hosting, retention, and outsourcing requirements apply?

Do not present the problem hypothesis as a confirmed fact until interviews or process observation validate it.
