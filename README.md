# Succezo RAG Chatbot — local-first, enterprise-grade

## What's new in v1.7.0 (2026-10-31) — identity capture + full production audit

- **Identity capture (v1.7):** when a visitor is logged in, their
  login name is captured; otherwise customer name + phone/email, or
  employee id in a company environment (`identity_mode`
  customer/employee/off, default customer). Identities are stored in
  a proper table with normalisation (email lowercased, phone digits
  only, employee id uppercased) and matching by any strong
  identifier, so a returning visitor who gives only an email still
  resolves to the same person and their further concerns **stack**
  under that identity instead of creating a duplicate. Optional
  `identity_required` blocks anonymous chat (422). API:
  `POST/GET /identities`, `GET /identities/lookup`, `GET
  /identities/{id}` (person + all stacked sessions); Chat sidebar
  "Who is chatting?" and Admin Identities tab; widget
  `data-identity` (off by default).
- **Production audit (v1.7, full report in
  `docs/PRODUCTION_AUDIT.md`):** P0 restore was non-atomic and could
  corrupt a live DB — now temp-file + atomic rename, with a
  `--db-path` option. P1s fixed: data ingest now registers a
  Document row (it previously indexed chunks invisibly); vector
  delete failures no longer delete the DB row; concurrent
  check-then-insert races roll back and converge instead of 500ing;
  identity identifiers are now uniquely indexed (phone/email/login/
  employee) so split identities cannot form; session delete and
  prune now clear orphan feedback/escalations; read-only API key
  can no longer download the raw database backup; preset-apply and
  config-import no longer return unmasked secrets; widget honours
  `identity_required` and only continues widget-created sessions;
  URL fetch truly streams under its 5 MB cap; stale running jobs
  are listable (`GET /ingest/jobs`) and reaped by an operator
  endpoint. Verdict: **CONDITIONALLY READY** for single-instance
  self-hosted use behind TLS with `API_KEY` set — see the audit
  for the remaining gaps and the verification still owed on Vu's
  machine.
- **Deployment requirement (audit):** the Streamlit frontend has no
  login of its own — it holds the operator API key server-side. Do
  not expose port 8501 publicly; bind it to localhost or put it
  behind VPN / reverse-proxy auth. The same applies to the API when
  `API_KEY` is unset: it is unauthenticated by design for local use.

## What's new in v1.6.0 (2026-10-31) — Succezo enterprise + premium theme

- **Succezo brand, blended across the codebase** from one source
  (`app/core/brand.py`): API title, `/health` brand/product/tagline,
  `Server`/`X-Brand` headers, Streamlit wordmark + footer, widget
  defaults, README and docs. Default title/welcome are now Succezo.
- **Premium theme, fully customisable:** mode dark (default) / light
  / system (follows the OS), accents Succezo blend (navy blue +
  peacock green + sunrise deep orange) / navy / peacock / sunrise,
  density comfortable/compact, motion on/reduced — all saved as
  settings, no restart, with a theme bar on Chat and Settings. Dark
  surfaces are three-step isolated (page / card / second surface)
  for real contrast, with a serif wordmark, a slow-sheen gradient
  brand rule, card rise and message fade-slide animations, and
  `prefers-reduced-motion` honoured.
- **Enterprise gaps closed:** read-only API key (`READONLY_API_KEY`,
  GET only, writes 403) and session retention pruning
  (`POST /admin/maintenance/prune-sessions`, audit-logged). Full
  comparison in `docs/ENTERPRISE_COMPARISON.md`, including the
  honest remaining gaps: SSO/OIDC, per-user RBAC/multi-tenancy,
  horizontal scaling and the incoming WhatsApp webhook.

## What's new in v1.5.0 (2026-10-30) — feature enhancements

- **Embeddable chat widget** (the last item from the earlier capability
  check): Admin → Embed Widget generates a one-line `<script>` snippet
  for any website. It is vanilla JS in a Shadow DOM, so the host page's
  CSS cannot break it, and it shows citations and the WhatsApp
  "Continue" button when a question is routed. Security is opt-in, not
  on by default: set `WIDGET_PUBLIC_CHAT_ENABLED=1` in the backend
  `.env` and restart, add the website's origin to `CORS_ORIGINS`, and
  the widget answers only in grounded rag mode at 60 questions/minute
  per visitor IP by default (`WIDGET_RATE_LIMIT_PER_MIN`). It cannot
  change the system prompt, read admin endpoints, or use the API key.
  Try it at `/api/v1/widget/demo` on your backend.
- **Conversation search in the Chat sidebar** (was API-only) and
  **model load settings in the Knowledge Base page** (n_ctx, GPU
  layers, threads — previously always backend defaults on Load).

## What's new in v1.4.1 (2026-10-30) — gap audit

A full re-audit of v1.4.0 found and fixed: (1) with `API_KEY` set only
in `.env`, the backend required a key the frontend never sent (the
frontend only read the environment) — the frontend client now also
reads `.env`, shell exports still win; (2) branding saved in
Settings/Admin (title, welcome message, starter questions) was never
rendered — the Chat page now shows them, with starter buttons and a
Regenerate-last-answer button; (3) session rename/delete/export
existed only as API routes — they are now in the Chat sidebar;
(4) re-indexing an extensionless URL failed — fetched content is now
saved with its extension and re-index falls back to it;
(5) `starter_questions` is now a validated setting instead of an
"unknown" key. Honest limits that remain by design, not bugs: the
light/dark theme setting is stored but Streamlit only applies themes
from its startup config, so it does not switch the UI at runtime;
user accounts/RBAC/multi-tenancy are not built; the embeddable chat
widget is not built; Docker compose and live Meta/Twilio sends still
need your machine and credentials.

## What's new in v1.4.0 (2026-10-30) — URL ingestion

Knowledge Base → "Ingest from a URL", or `POST /api/v1/ingest/url`
with `{"url": ..., "collection": ...}`: fetches an HTML, text,
Markdown, PDF or DOCX page and indexes it, with citations showing the
full URL. SSRF-protected by design: only http/https, no embedded
credentials, literal IPs and every DNS-resolved address must be
globally routable, every redirect target is re-validated, 5 MB body
cap, 5 redirects max, unsupported types rejected. Private/intranet
URLs are refused by default; an operator can allow them with
`URL_INGEST_ALLOW_PRIVATE=1` in `.env` (an env flag, deliberately not
a UI toggle, since it is a security boundary). Private destinations
are fetched without an egress proxy, so a proxy cannot redirect them
elsewhere. Same content fetched twice is deduped, like file uploads.

## What's new in v1.3.1 (2026-10-30) — short-query WhatsApp link

The wa.me link in a no-answer escalation now carries a **short**
version of the user's question (default 120 characters, word-boundary
truncation, configurable as `whatsapp_link_query_chars` in 20–500, in
Admin → WhatsApp Routing). The full question is still stored in the
escalation and still sent in full via Meta/Twilio, so the human agent
loses no context — only the tapped link stays short.

## What's new in v1.3 (2026-10-30) — fix-all pass

Closes every remaining item from the v1.2 audit that is fixable
without changing the product's single-operator design (see
`docs/PRODUCTION_AUDIT.md`, v1.3 addendum): KB strategy picker now
actually sent to the backend; chunk-strategy validation matches the
4 implemented strategies; constant-time API-key comparison; hot-copy
backups (SQLite backup API) + offline restore script +
server-side backup download (the old browser link broke in Docker);
bounded model-download pool; BM25 cache invalidated on every index
change; built-in TLS option (`scripts/make_cert.sh`, `run.py
--ssl-cert/--ssl-key`); pinned `requirements.lock`; pip-audit run
(ChromaDB CVEs assessed: they attack Chroma's HTTP server, which this
app never starts — see audit addendum); every frontend page now shows
a friendly error instead of a traceback on backend/API-key failures.
Real-model verification finally done: Qwen2.5-0.5B-Instruct Q4_K_M
loaded via the API in 2s and answered a grounded RAG question with a
citation (backend `llama_cpp`, 10.1 tok/s). Browser E2E was skipped at
your choice (browser tool cannot reach loopback); frontend HTTP 200
and backend health were verified instead. Docker cannot run in this
VM (no Docker binary), so compose remains unrun here — its YAML
parses cleanly. Tests: **53 passed**, ruff clean, mypy clean.

## What's new in v1.2 (2026-10-30) — production audit

Full audit report: `docs/PRODUCTION_AUDIT.md`. Verdict: **conditionally
ready** for single-instance self-hosted use behind a TLS reverse proxy
with `API_KEY` set — not a public multi-user service (no user accounts
by design). Fixes: `/metrics` and `/logs` now require the API key,
security headers, rate limiting on chat/ingest/download, global error
handling (no stack traces to clients), startup config validation,
atomic chat turns, job state machine, WhatsApp send idempotency,
chunked uploads with magic headers, settings validation (typos flagged
in `unknown_keys`), model path traversal guard, pagination, audit log
(`GET /admin/audit`), N+1 fix for sessions, bounded worker pool and
embedding cache, frontend session picker + multi-turn persistence fix,
Docker non-root + healthcheck, CI, and `scripts/quality_gate.sh`.
Tests: **48 passed** (was 30), ruff clean, mypy clean.

Security note: if `API_KEY` is unset, the app is unauthenticated and
must stay on localhost or behind a proxy with auth + TLS. The backend
logs a loud warning on startup if it binds a non-loopback host with no
key. The frontend must use the same `API_KEY`.

## What's new in v1.1 (2026-10-30)

- **Real ChromaDB, persistent** — now a core dependency, not just an
  interface. Fixed two Chroma bugs: collections are created with cosine
  space (the default L2 gave negative scores and broke the evidence
  gate), and `add` is a true upsert. Old L2 collections: delete the
  collection and re-ingest once.
- **Standalone mode** — `python3 run.py` starts backend + Streamlit,
  waits for health, opens the browser, stops both on Ctrl-C. No Docker.
- **WhatsApp no-answer routing** — when the chatbot has no actual answer
  (strict no-evidence, or no model and no chunks), it creates an
  escalation and shows a WhatsApp panel in Chat. GUI-level mapping in
  the Admin panel (trigger × collection → number, template, provider).
  Providers: Meta WhatsApp Cloud, Twilio WhatsApp, or manual wa.me link
  (default). Manual never claims "sent"; unconfigured providers fail
  visibly and are not recorded as sent.
- **Admin panel** — new Streamlit page (Admin) with tabs for branding,
  model & retrieval, WhatsApp routing, escalations, prompt templates,
  feedback & analytics, and system (config export/import, backup).
  Every setting takes effect without restarting; secrets are masked.
- **Bug fixes** — true token streaming (was re-streaming a finished
  answer), full-corpus BM25 (was limited to vector candidates),
  analytical queries actually wired (was documented only), per-document
  delete/re-index from saved uploads, and `/sessions/search` no longer
  shadowed by `/sessions/{id}`. Full list: `docs/GAP_AUDIT_v1.1.md`.
- **Modern features** — answer feedback, conversation search, prompt
  templates with `{{variables}}`, chunk viewer, model download from
  Hugging Face (background job), config export (secrets masked), backup
  zip, analytics endpoint.

A self-hosted chatbot that runs GGUF models through llama.cpp, ingests
CSV/JSON data and knowledge-base documents (PDF, DOCX, TXT, MD, HTML),
retrieves relevant context with hybrid vector + BM25 search, and answers
grounded in that context — with citations, strict mode, and every
important behaviour configurable from the UI or YAML, without restarting.

Backend: **FastAPI + Uvicorn** · Frontend: **Streamlit** (Chat, Knowledge
Base, Data, Settings, Logs) · Vector store: **ChromaDB** (persistent,
with an in-memory fallback behind the same interface) · Embeddings:
**sentence-transformers** (BAAI/bge-small-en-v1.5) or a zero-dependency
hash fallback · Storage: **SQLite (SQLAlchemy)**.

## Quick start

```bash
cp .env.example .env
python3 -m venv .venv && source .venv/bin/activate
pip install -e .            # core: FastAPI, pandas, pypdf, python-docx, chromadb
pip install -e .[full]      # + llama-cpp-python, sentence-transformers, streamlit
pip install -e .[dev]       # pytest, ruff, mypy

# Standalone (recommended): backend + frontend, one command
python3 run.py              # backend :8000, frontend :8501, opens browser
python3 run.py --backend-only

# Or manually:
uvicorn app.main:app --port 8000
streamlit run frontend/app.py
```

Or with Docker (backend + frontend):

```bash
docker compose up --build
# backend http://localhost:8000/docs · frontend http://localhost:8501
# or: make run
```

## Model download (GGUF)

Put GGUF files in `models/` (gitignored, never shipped in the zip).
Example with `huggingface-cli` (install: `pip install huggingface-hub`):

```bash
# Small, CPU-friendly instruct model (check its licence before use):
huggingface-cli download Qwen/Qwen2.5-0.5B-Instruct-GGUF \
  qwen2.5-0.5b-instruct-q4_k_m.gguf --local-dir models
# Larger quality option:
huggingface-cli download bartowski/Llama-3.2-3B-Instruct-GGUF \
  Llama-3.2-3B-Instruct-Q4_K_M.gguf --local-dir models
```

Then load it from the Knowledge Base page (Models section) or:

```bash
curl -X POST localhost:8000/api/v1/models/load -H 'Content-Type: application/json' \
  -d '{"model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "load": {"n_ctx": 4096, "n_gpu_layers": 0}}'
```

### llama-cpp-python build flags

CPU (default, works everywhere):

```bash
pip install 'llama-cpp-python'
```

CUDA (GPU offload — set `n_gpu_layers` in the UI, e.g. 999 for full offload):

```bash
CMAKE_ARGS="-DGGML_CUDA=on" pip install 'llama-cpp-python' --no-cache-dir
```

Metal (macOS, usually automatic):

```bash
CMAKE_ARGS="-DGGML_METAL=on" pip install 'llama-cpp-python' --no-cache-dir
```

Alternative: run the official `llama-server` binary and set
`LLM_BACKEND=server` + `LLAMA_SERVER_URL=http://localhost:8080` in `.env`.
The runner then calls its OpenAI-compatible API and no in-process build
is needed.

## Usage walkthrough

1. **Load a model** — Knowledge Base page → Models → Load. The header
   badge in Chat shows the real status; without a model, answers are
   grounded extractive quotes labelled `fallback_extract`.
2. **Ingest a PDF** — Knowledge Base page → upload a PDF → poll the job
   → it appears under Collections with its chunk count.
3. **Ingest CSV** — Data page → upload `data/sample.csv` → preview and
   schema are shown → job completes → ask "Acme Widget price" in Chat.
4. **Ask a grounded question** — Chat page, mode `rag`, select the
   collection. Expand "Sources" under the answer for file, chunk, score.
5. **Strict mode** — mode `rag_strict`: an out-of-scope question returns
   exactly `not found in knowledge base`. No invention, no LLM call.
6. **Change a setting** — Settings page → save → it takes effect on the
   next request (stored as a DB override; no restart). Presets:
   `balanced`, `precise`, `creative` in `config/presets/`.
7. **Analytical questions** — with a CSV loaded, ask "What is the total
   price?" or "Show top 2 by price". These run through the whitelisted
   pandas engine (no eval/exec); anything else falls back to RAG.

## API (versioned, OpenAPI at /docs)

| Route | Purpose |
|---|---|
| POST /api/v1/chat, POST /api/v1/chat/stream (SSE), POST /api/v1/chat/cancel | Chat, streaming, cancellation |
| GET/POST/DELETE /api/v1/sessions, GET /api/v1/sessions/{id}/export | Conversations + export (JSON/Markdown) |
| GET /api/v1/models, POST /api/v1/models/load, POST /api/v1/models/unload | GGUF discovery, hot-swap |
| POST /api/v1/ingest/documents, POST /api/v1/ingest/data, GET /api/v1/ingest/jobs/{id} | Background ingestion + polling |
| GET/POST/DELETE /api/v1/collections, GET /api/v1/collections/{id}/documents | Namespaces |
| GET/PUT /api/v1/settings, GET/POST /api/v1/presets, POST /api/v1/presets/{name}/apply | Settings + presets |
| GET /api/v1/health, GET /api/v1/metrics, GET /api/v1/logs | Health, metrics, log ring |
| GET/POST/DELETE /api/v1/whatsapp/mappings, GET /api/v1/whatsapp/escalations, POST /api/v1/whatsapp/escalations/{id}/send | WhatsApp mapping + escalation queue + provider send |
| POST /api/v1/feedback, GET /api/v1/sessions/search, GET/POST /api/v1/prompt-templates | Feedback, conversation search, prompt templates |
| GET /api/v1/collections/{id}/chunks, DELETE /api/v1/collections/{id}/documents/{doc}, POST .../reindex | Chunk viewer, per-document delete/re-index |
| GET /api/v1/admin/analytics, GET /api/v1/admin/config/export, POST /api/v1/admin/config/import, GET /api/v1/admin/backup, POST /api/v1/models/download | Analytics, config, backup, model download |

## Configuration precedence

`config/default.yaml` < `.env` / environment < UI overrides (SQLite
`settings` table) < per-request `overrides` in a chat call.
Copy `.env.example` to `.env`. Set `API_KEY` to require `X-API-Key`
on all API routes except `/health`.

## Tests & verification

```bash
pytest -q                          # 96 tests, mocked LLM, no model needed (Chroma tests skip if chromadb missing)
bash scripts/check.sh              # live server: health → CSV ingest → grounded chat → strict refusal → settings
bash scripts/quality_gate.sh       # format + lint + types + tests + migration test + live check
python3 scripts/smoke_test.py http://localhost:8000
# HTTPS (local, self-signed): bash scripts/make_cert.sh
#   python3 run.py --ssl-cert certs/cert.pem --ssl-key certs/key.pem
# Restore a backup (server stopped): python3 scripts/restore_backup.py llama-rag-backup.zip
```

Verification checklist (do these in order):
- [ ] `docker compose up` or `make run` starts backend + frontend
- [ ] A GGUF model loads from the UI; responses stream token by token
- [ ] A CSV and a PDF upload and can be queried, with correct citations
- [ ] Strict RAG mode refuses out-of-scope questions
- [ ] Changing any setting in the UI takes effect without restarting

## Troubleshooting

- **"llama-cpp-python is not installed"** — install `[full]` (see build
  flags above) or switch to `LLM_BACKEND=server` with `llama-server`.
- **"No model loaded" / fallback answers** — this is the honest
  no-model mode, not an error: load a GGUF (step above) to get LLM answers.
- **ChromaDB not installed** — the app falls back to the in-memory
  store (shown in `/health` as `in_memory`); data does not persist
  across restarts in that mode. Install `chromadb` for persistence.
- **Port already in use** — set `API_PORT` in `.env` (backend) and
  `BACKEND_URL` for the frontend.
- **PDF text is empty** — scanned/image PDFs have no text layer; OCR
  is not included (see ARCHITECTURE.md limitations). Use a text PDF
  or convert it first.
- **Slow first answer** — model loading is lazy on first chat; later
  answers reuse the loaded model. Reduce `n_ctx` or use a smaller
  quantisation (Q4_K_M) on CPU-only machines.
