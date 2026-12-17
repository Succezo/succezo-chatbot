# Architecture overview

## Components and data flow

```
User ──► Streamlit frontend (frontend/app.py + pages/)
              │  HTTP /api/v1
              ▼
FastAPI backend (app/main.py)
  ├─ Routers: chat (SSE), models, ingest, collections, sessions, settings, health
  ├─ Services: ChatService, IngestService
  ├─ RAG: loaders → chunking → embeddings → vector store → retriever (BM25+vector RRF, MMR, rerank)
  │         → prompt_builder (context in <retrieved> tags, strict rule)
  ├─ LLM: LlamaRunner (llama-cpp-python in-process, or llama-server HTTP)
  ├─ DB: SQLite via SQLAlchemy (sessions, messages, documents, presets, settings, jobs)
  └─ Vector store: ChromaDB when installed, else in-memory (same interface)
```

### Chat flow
1. `POST /api/v1/chat` (or `/chat/stream` SSE) loads effective config
   (YAML < .env < DB overrides < per-request overrides).
2. History is loaded from SQLite. If mode != chat, the Retriever queries
   the selected collections: vector search + BM25, fused by Reciprocal
   Rank Fusion, diversified by MMR, optionally reranked.
3. A chunk counts as evidence only with a keyword hit or a strong vector
   score (see retriever.py). In `rag_strict` with no evidence, the
   service returns `not found in knowledge base` without calling the LLM.
4. `prompt_builder` assembles system prompt + `<retrieved>` context +
   trimmed history + question, fitting inside `n_ctx - max_tokens`.
5. `LlamaRunner` streams tokens (one lock, cancellable). Metrics
   (latency, approx tokens/sec) are recorded with the assistant message.
6. If no model is loaded, the service returns an extractive answer
   quoted from the retrieved chunks, labelled `fallback_extract`.

### Ingest flow
1. Upload (multipart) or data ingest (base64 CSV/JSON/JSONL) creates an
   `IngestJob` row and returns its ID immediately.
2. A background thread parses the file (pypdf / python-docx / txt / md /
   html, or pandas for data), detects duplicates by SHA-256 per
   collection, chunks, embeds, and writes to the vector store.
3. The UI polls `GET /api/v1/ingest/jobs/{id}` for status/detail/error.

### Swappable interfaces (the point of the abstraction)
- `Embedder` protocol: `HashEmbedder` / `SentenceTransformerEmbedder` /
  `LlamaCppEmbedder`. Never mix two embedding spaces in one collection.
- `VectorStore` protocol: `ChromaVectorStore` / `InMemoryVectorStore`.
  FAISS or Qdrant can be added by implementing the same five methods.
- `LlamaRunner` backends: `llama_cpp` / `server` / `none`.

## File tree

```
app/
  api/            routers: chat, models, ingest, collections, sessions, settings, health
  core/           config.py (pydantic-settings), logging.py, security.py, errors.py
  llm/            runner.py, templates.py, params.py
  rag/            loaders.py, chunking.py, embeddings.py, vectorstore.py, retriever.py, prompt_builder.py
  data/           csv_json_ingest.py, schema_inference.py, query_engine.py
  db/             models.py, repo.py, migrations/001_init.sql
  services/       chat_service.py, ingest_service.py
  main.py
frontend/         app.py (Chat), pages/2_Knowledge_Base.py, 3_Data.py, 4_Settings.py, 5_Logs.py, api_client.py
config/           default.yaml, presets/*.yaml
models/           GGUF files (gitignored, not shipped)
tests/            unit + integration (mocked LLM)
scripts/          smoke_test.py, check.sh
data/             sample.csv, sample.json, sample.md
Dockerfile, docker-compose.yml, .env.example, Makefile, README.md
```

## v1.2 additions (production audit)

- **Security:** headers middleware, per-IP rate limiting (chat/ingest/
  download), global 500 handler, metrics/logs auth-gated, CORS
  credentials off for wildcard origins, startup config validation.
- **Data integrity:** atomic conversation turns, job state machine,
  SQLite FK pragma, indexes for existing DBs, unique (collection, hash),
  append-only audit log (`audit_log`, `GET /admin/audit`).
- **Validation:** settings schema (known keys validated, unknown keys
  flagged), request validators (blank message, mode, collection,
  model path, filename), chunked uploads + magic headers.
- **Operations:** `/ready` readiness endpoint, lifespan startup,
  Docker non-root + healthcheck, compose health dependency, CI,
  `scripts/quality_gate.sh`, `migrations/002_v12.sql`.

## v1.1 additions

- **WhatsApp flow:** strict no-evidence or no-model-no-chunks →
  `ChatService._maybe_escalate()` → mapping lookup (trigger × collection)
  → `Escalation` row (status `pending_manual` for manual, `sent` only
  after a provider HTTP success) → returned in the chat response →
  Chat page shows a wa.me link button + copyable message. Admin panel
  lists the queue and can retry a provider send per escalation.
- **Standalone:** `run.py` (backend subprocess + Streamlit subprocess,
  health polling, browser open, clean shutdown). No Docker required.
- **ChromaDB:** persistent, cosine space, cached clients, upsert,
  `get_all()` for full-corpus BM25, `delete_where()` for per-document
  delete. In-memory store remains only when chromadb is not installed.
- **Data sources:** tabular uploads are saved under
  `data_store/uploads/` and registered in `data_sources`, so analytical
  queries and document re-indexing can reload the original file.

## Assumptions (explicit)
- Single-process deployment is the default: one lock guards llama.cpp
  state, and the in-memory vector store is a process singleton. For
  multi-worker deployment, use ChromaDB (persistent) and one backend
  replica, or an external llama-server.
- The default embedder in this repo is the zero-dependency hash
  embedder, so the repo runs and tests pass with no downloads. For
  production semantic search, set `EMBEDDING_KIND=sentence_transformers`
  (BAAI/bge-small-en-v1.5) and re-index — do not mix spaces.
- BM25 for Chroma collections scores the vector candidates' texts
  (see retriever.py trade-off note); a dedicated BM25 index is the
  follow-up for very large Chroma collections.
- The analytical query engine covers whitelisted aggregates only
  (sum/mean/count/min/max/top-N, optional group-by). Anything else
  falls back to RAG. It never evals user text.
