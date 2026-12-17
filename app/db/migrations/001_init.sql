-- v1 schema (mirrors app/db/models.py; applied by create_all on startup).
CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, title TEXT, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, session_id TEXT REFERENCES sessions(id), role TEXT, content TEXT, citations_json TEXT, meta_json TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, collection TEXT, filename TEXT, content_hash TEXT, chunk_count INTEGER, status TEXT, error TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS presets (id TEXT PRIMARY KEY, name TEXT UNIQUE, config_json TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value_json TEXT);
CREATE TABLE IF NOT EXISTS ingest_jobs (id TEXT PRIMARY KEY, kind TEXT, status TEXT, detail_json TEXT, error TEXT, created_at REAL);
