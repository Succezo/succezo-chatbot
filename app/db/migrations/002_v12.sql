-- Migration 002 (v1.2): audit log + indexes for pre-existing databases.
-- Apply AFTER one startup with v1.2: startup's create_all() creates the
-- v1.1 tables (whatsapp_mappings, escalations, feedback,
-- prompt_templates, data_sources) and the v1.2 audit_log table on a
-- pre-existing DB, and ensure_indexes() creates the same indexes as
-- this file. This file is therefore the SQL equivalent for operators
-- who prefer to apply indexes manually, not a standalone replacement
-- for the startup migration. Idempotent (IF NOT EXISTS throughout).

CREATE TABLE IF NOT EXISTS audit_log (
    id VARCHAR PRIMARY KEY,
    action VARCHAR NOT NULL,
    resource VARCHAR DEFAULT '',
    detail TEXT DEFAULT '',
    request_id VARCHAR DEFAULT '',
    created_at FLOAT
);

CREATE INDEX IF NOT EXISTS ix_sessions_updated_at ON sessions (updated_at);
CREATE INDEX IF NOT EXISTS ix_messages_created_at ON messages (created_at);
CREATE INDEX IF NOT EXISTS ix_escalations_created_at ON escalations (created_at);
CREATE INDEX IF NOT EXISTS ix_audit_log_created_at ON audit_log (created_at);
CREATE INDEX IF NOT EXISTS ix_audit_log_action ON audit_log (action);
-- Unique index on (collection, content_hash) enforces the dedup rule at
-- the DB level. If an old DB already has duplicates, this statement
-- fails and must be resolved by deleting the duplicate rows first;
-- the application still dedupes via upsert logic in that case.
CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_collection_hash
    ON documents (collection, content_hash);
