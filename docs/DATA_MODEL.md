# Data model (logical)

UUIDs for entities, SHA-256 for content. **Knowledge-plane** tables have `visibility='public'` and `tenant_id NULL`.
**Tenant-plane** tables have `tenant_id NOT NULL` and are protected by RLS (M9). Never overwrite: new versions are new rows.

## Knowledge plane
- **Issuer**: id, name, jurisdiction, website
- **Instrument**: id, issuer_id, instrument_type (`act | directive | notice | guideline | circular | regulation`), title, reference_no, jurisdiction, topic_tags[]
- **InstrumentVersion**: id, instrument_id, version_label, status (`draft | in_force | superseded | revoked`), effective_from, effective_to, published_on, source_url, retrieved_at, sha256, storage_key, reuse_terms, parser_name/version
  - unique (instrument_id, sha256)
- **VersionRelation**: from_version_id, to_version_id, relation (`supersedes | amends | revokes | implements`), effective_on, provision_scope (nullable: partial amendments)
- **Provision**: id, version_id, parent_id, path (normalised), label, heading, text, page_start/end, char_start/end, depth, content_hash
- **Definition**: id, version_id, term, definition_provision_id, scope_provision_id (nullable = whole instrument)
- **CrossReference**: from_provision_id, to_provision_id (nullable if unresolved), raw_text, resolved
- **RetrievalUnit**: id, provision_id, contextual_header, text, token_count, visibility, tenant_id, metadata_json, embedding (vector), tsv (tsvector)
- **Obligation**: id, version_id, provision_id, quote_char_start/end, actor, modality (`shall | shall_not | may | should`), action, object, conditions, deadline_text, thresholds_json (normalised numbers and units), topic_tags[], severity_tag, status (`suggested | verified | rejected`), lineage_id (stable across versions), extraction_run_id, verified_by, verified_at, reason

## Tenant plane
- **Tenant**, **User**(tenant_id, external_subject, role, active)
- **PolicyDocument**: id, tenant_id, title, owner, department, version, approved_on, next_review_on, sha256, storage_key, status
- **PolicySegment**: id, tenant_id, policy_id, path, heading, text, page, char offsets, topic_tags[] (+ its own retrieval unit and embedding)
- **GapAnalysis**: id, tenant_id, policy_id, scope_json, as_of, run_id, status (`running | awaiting_review | reviewed | published`), stats_json
- **GapFinding**: id, tenant_id, gap_analysis_id, obligation_id, coverage (`covered | partial | missing | unclear`), policy_segment_ids[], rationale, suggested_risk, risk_basis, suggested_action, review_status (`suggested | accepted | edited | rejected`), reviewer_id, reviewer_reason, row_version
- **ChangeAnalysis**: id, tenant_id (nullable for the public diff), from_version_id, to_version_id, run_id, status
- **ProvisionChange**: id, change_analysis_id, change_type (`added | removed | modified | moved | renumbered`), from_provision_id, to_provision_id, diff_json
- **ObligationChange**: id, change_analysis_id, lineage_id, change_type (`new | removed | tightened | relaxed | clarified`), from_obligation_id, to_obligation_id, rationale
- **ImpactItem**: id, tenant_id, obligation_change_id, policy_segment_id, departments[], rationale
- **RemediationTask**: id, tenant_id, source (`gap_finding | obligation_change`), source_id, title, description, owner_department, suggested_due_on, status (`draft | approved | in_progress | done | cancelled`), approved_by
- **Report**: id, tenant_id, kind (`gap | change`), source_id, version, content_json, rendered_storage_key, status (`draft | approved | published`), approved_by, approved_at
- **Conversation**: id, tenant_id, created_by, created_at. Read only by its creator, within the tenant (Alembic `0005`)
- **ConversationTurn**: id, conversation_id + tenant_id (composite foreign key), seq (unique per conversation), question, request_hash, as_of, idempotency_key (unique per conversation), run_id, answer_json (written once), created_at. Evidence and full citations stay with the run

## Runtime and audit
- **AgentRun**: id, tenant_id, task_type, principal_id, status, started_at, ended_at, budget_json, cost_estimate, graph_version
- **AgentStep**: id, run_id, node, mode, tool_name, input_redacted, output_redacted, model, prompt_version, tokens_in/out, latency_ms, outcome
- **Checkpoint** tables: owned by the LangGraph Postgres saver
- **RetrievalTrace**: id, run_id, query_hash, config_json, stages_json (unit IDs and ranks per stage), as_of
- **AuditEvent** (append-only, enforced by DB trigger): id, tenant_id, actor_type (`user | agent | system`), actor_id, event_type, entity_type, entity_id, correlation_id, run_id, payload_redacted, created_at

## State machines (domain, unit-tested transition tables)
- **InstrumentVersion ingestion:** `registered → fetched → parsed → indexed → obligations_suggested → obligations_verified`, plus `failed_retryable | failed_terminal | needs_manual_review`
- **Obligation:** `suggested → verified | rejected`. Re-extraction creates new rows linked by `lineage_id`.
- **GapFinding:** `suggested → accepted | edited | rejected`. After report publication it's frozen.
- **RemediationTask:** `draft → approved → in_progress → done`, or `→ cancelled`
- **Report:** `draft → approved → published` (immutable once published)

## Integrity rules
- FK constraints everywhere, and tenant-scoped unique keys.
- Effective-date resolution is a tested domain function: `resolve_in_force(instrument_ids, as_of) -> versions`.
- Alembic migrations only. A merged migration is never edited.
