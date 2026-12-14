# Data model (initial logical model)

Use UUIDs unless a deterministic content-derived identifier is more appropriate. Add tenant_id to all tenant-owned records from the start, even if the demo has one tenant.

## Entities

### Tenant
- id, name, created_at

### User
- id, tenant_id, external_subject, role, active, created_at

### Document
- id, tenant_id, case_id nullable, filename, mime_type, sha256, storage_key, document_type, status, uploaded_by, created_at
- status: uploaded | processing | needs_review | indexed | failed | archived

### DocumentPage
- id, document_id, page_number, extracted_text, parser_name, parser_version, page_quality, layout_json

### Extraction
- id, document_id, schema_name, schema_version, model_provider, model_name, prompt_version, raw_output_redacted, validation_status, created_at

### ExtractedField
- id, extraction_id, field_name, value_json, status, confidence, source_page, source_region_json, reviewer_value_json, reviewed_by, reviewed_at

### PolicyDocument
- id, tenant_id, title, policy_code, version, status, effective_from, effective_to, owner, access_scope, source_document_id

### Chunk
- id, tenant_id, source_type, source_id, page_number, section_path, chunk_text, token_count, content_hash, embedding_ref, metadata_json

### ReviewCase
- id, tenant_id, reference_code_synthetic, status, created_at, updated_at

### ReviewPack
- id, case_id, generated_at, generator_version, content_json, status

### AuditEvent
- id, tenant_id, actor_type, actor_id, event_type, entity_type, entity_id, correlation_id, event_payload_redacted, created_at

## Data integrity
- Enforce foreign keys and tenant-scoped queries.
- Use unique constraints for document content hash per tenant where appropriate.
- Keep audit events append-only at application level.
- Do not overwrite previous extraction results; create a new extraction version.
- Store values as typed JSON or normalised columns based on query needs.
- Avoid putting raw PII in event payloads.
