# Gap audit v1.1 — what was broken or missing, and what changed

Audit date: 2026-10-30. Baseline: v1.0 (19 tests, ruff + mypy clean).
All items below were found by re-reading the code and re-running the
live smoke test, not by user report — the user only said "fix a bug",
so the audit defines which bugs.

## Bugs fixed (behaviour was wrong, not just missing)
1. **Streaming was fake.** `/chat/stream` ran the full chat (joining all
   runner tokens), recorded the messages, then re-streamed the finished
   answer word-by-word. A slow model therefore showed nothing until it
   finished. Fixed: `ChatService.stream_chat()` now yields runner tokens
   as they arrive and records messages only after the stream ends
   (or is cancelled).
2. **BM25 was limited to vector candidates for Chroma.** The retriever
   scored only the top vector hits, so a pure keyword match outside the
   vector top-k could never win. Fixed: the vector store now exposes
   `get_all()` (Chroma `collection.get()`, in-memory list), and BM25
   scores the full corpus in the selected collections.
3. **Chroma upsert crashed on re-ingest.** `collection.add()` with an
   existing ID raises in Chroma, while the in-memory store silently
   skipped updates — so "incremental upsert by ID" worked in tests and
   failed in production. Fixed: both stores now upsert (replace text,
   embedding and metadata for an existing ID).
4. **Chroma client was recreated on every request.** `get_vectorstore()`
   built a new PersistentClient per call. Fixed: clients are cached per
   persist directory; the in-memory store remains a process singleton.
5. **Analytical mode was documented but never wired.** `query_engine`
   existed, `chat_service` only mentioned it in a comment. Fixed: data
   ingests now register a `DataSource` (file saved under
   `data_store/uploads/`), and chat tries a whitelisted aggregate plan
   against registered DataFrames for the selected collections before
   falling back to RAG. The LLM only explains a computed result.
6. **Per-document delete did not remove chunks.** Only whole-collection
   delete existed, and chunk metadata had no document key. Fixed:
   chunks carry `doc_hash`, stores expose `delete_where()`, and the
   admin API deletes a document's chunks + DB row together.

## Gaps closed (features that were specified or obviously expected)
- **ChromaDB is now real and tested**, not just an interface: it is a
  core dependency, and a persistence test ingests, restarts the store
  object, and queries the same collection.
- **Standalone mode:** `python run.py` starts backend + Streamlit,
  waits for health, opens the browser, and shuts both down on Ctrl-C.
  No Docker required.
- **WhatsApp no-answer routing:** mappings (trigger × collection →
  number, template, provider), escalations queue, and three providers —
  Meta WhatsApp Cloud, Twilio WhatsApp, and manual `wa.me` link. If no
  provider is configured, nothing is recorded as sent; the UI shows the
  link and a copyable message instead.
- **Admin panel:** a dedicated Streamlit page with tabs for branding,
  model, retrieval, WhatsApp mapping, escalations, prompt templates,
  feedback, analytics, config import/export, and backup.
- **Modern features added:** answer feedback (thumbs + comment),
  conversation search, prompt templates with `{{variables}}`,
  chunk viewer, document re-index from the saved upload, model
  download from Hugging Face (background job, if huggingface-hub is
  installed), config export that masks secrets, and an analytics
  endpoint (sessions, messages, escalations, feedback, avg latency).
- **Secrets masking:** settings/preset/config-export responses never
  return a value for any key containing `token`, `secret`, or `api_key`
  — only a `*_set` boolean. The full value is readable only inside the
  backend process that sends the WhatsApp message.

## Deliberately NOT added (scope control)
- No user accounts / multi-tenancy (API-key auth already exists; user
  management is a separate project).
- No OCR for scanned PDFs, no voice input, no multi-worker deployment.
  Single-process + Chroma persistence is the supported standalone shape.
- No automatic WhatsApp sending without explicit admin configuration.
  The default route is the manual wa.me link, which cannot fake delivery.
