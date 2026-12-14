# Architecture

## Style
A modular monolith with **ports & adapters** (ADR-000) and a **LangGraph agent runtime** layered on top of plain
services (ADR-004). The domain is pure. Services implement capabilities such as ingestion, retrieval, extraction, and diffing.
Agents orchestrate services through allow-listed tools. Vendors live only in adapters. Import rules are
enforced by `tests/architecture/test_layering.py`.

## System context

```mermaid
flowchart TB
  user[Compliance officer · analyst · auditor] --> ui[Reviewer UI / API clients / MCP]
  ui --> api
  subgraph app[RegComply GH · modular monolith]
    api[API · auth · tenant scope · errors · runs]
    agents[Agent runtime · LangGraph<br/>Supervisor + 6 agents · tools · HITL · checkpoints]
    svc[Services<br/>ingestion · retrieval · obligations · gap · diff · reporting · audit]
    dom[Domain<br/>provision tree · obligations · findings · version resolution · rules]
    ports[Ports]
    api --> agents --> svc --> dom
    api --> svc
    svc --> ports
    agents --> ports
  end
  ports --> pg[(PostgreSQL + pgvector<br/>corpus · register · findings · FTS · vectors<br/>audit · checkpoints · RLS)]
  ports --> obj[(Object storage<br/>immutable originals)]
  ports --> llm[LLM: mock · Claude · OpenAI · Ollama/vLLM]
  ports --> emb[Embeddings · reranker: local or hosted]
  ports --> parse[Parser: pdf text · Docling · HTML]
  ports --> src[Regulator sources: opt-in fetcher]
```

## Two planes
- **Knowledge plane (shared, read-only):** the public regulatory corpus. Instruments, versions, provision trees, definitions, cross-references, the obligation register, and indexes. Visibility is `public`.
- **Tenant plane (private):** internal policies, policy segments, gap analyses, findings, change impacts, tasks, reports, conversations, and runs. Everything carries `tenant_id` and is protected by RLS (M9).

Retrieval always filters to `visibility = public OR tenant_id = :caller_tenant` **inside** the query.

## Ports (initial set)

| Port | Mock | Local | Hosted (optional) |
|---|---|---|---|
| `ObjectStorage` | memory | filesystem | S3-compatible |
| Repositories (tenant-scoped) | memory | SQLAlchemy/Postgres | — |
| `DocumentParser` | fixture | pypdf/pdfplumber + HTML parser | Docling |
| `LLMProvider.generate_structured / tool_loop` | scripted | Ollama/vLLM | Claude, OpenAI |
| `EmbeddingProvider` | hash vectors | sentence-transformers (bge/e5) | API embeddings |
| `LexicalIndex` / `VectorIndex` | memory | Postgres FTS / pgvector HNSW | Qdrant (only if ADR-justified) |
| `Reranker` | identity | cross-encoder (bge-reranker) | API reranker |
| `Checkpointer` | memory | LangGraph Postgres saver | — |
| `SourceFetcher` | fixture | HTTP fetcher (allow-listed domains, rate-limited) | — |
| `Clock`, `IdGenerator` | fixed | system | — |

## Source tree

```text
src/financial_docs_copilot/
  core/        config, logging, correlation, errors, security, clock, ids
  domain/      instruments.py provisions.py definitions.py obligations.py policies.py
               findings.py changes.py tasks.py reports.py versioning.py (as-of resolution) rules/
  ports/       storage, repos, parser, llm, embeddings, index, reranker, checkpointer, fetcher
  services/    ingestion/ retrieval/ obligations/ policy_analysis/ gap/ diff/ reporting/ audit/
  agents/      state.py graph.py tools/registry.py tools/*.py hitl.py budgets.py
               nodes/supervisor.py research.py policy_analysis.py gap_analysis.py monitoring.py reporting.py
               nodes/citation_verifier.py
  adapters/    storage/ db/ memory/ parsing/ llm/ embeddings/ index/ rerank/ fetch/
  api/         health corpus policies knowledge gap_analyses changes tasks reports runs approvals
  evals/       datasets, metrics, runners, report writer
config/        agents.yaml (contracts, budgets, allow-lists), risk_matrix.yaml, topics.yaml, evals/*.yaml
```

## Deployment shapes
- **Local dev:** `make up` (Postgres/pgvector) + `make run`. Mock providers by default.
- **Demo:** a single container + managed Postgres. Public corpus only, plus synthetic policies. Auth on.
- **Bank pilot (future, not built):** inside the institution's network, with a local-model profile, OIDC SSO, secrets from a vault, and RLS enforced. The public corpus is synced in, and internal policies never leave.
