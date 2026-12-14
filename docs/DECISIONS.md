# Architecture decision log

Record material decisions using this template.

## ADR-000 — Initial architecture
- Status: proposed
- Context: portfolio MVP needs document ingestion, RAG, and human review while remaining practical to build.
- Decision: modular monolith; FastAPI; PostgreSQL/pgvector; provider interfaces; synthetic data only.
- Consequences: easier local development and testing; some future scale concerns are intentionally deferred.
- Revisit when: measured throughput, team ownership, or deployment constraints require service separation.

## New decisions
For each decision include date, context, options considered, decision, consequences, and revisit trigger.
