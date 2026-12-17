# Production Audit — Succezo RAG Chatbot v1.2

## v1.6.0 addendum — Succezo enterprise + premium theme (2026-10-31)

Brand + theme: app/core/brand.py (single source), frontend/theme.py
(shared, loads brand.py from disk), theme settings validated
(theme_mode/accent/density/motion), dark default, widget theme
(dark/light/system + accents + animations). Enterprise: read-only
API key, session prune endpoint. Comparison:
docs/ENTERPRISE_COMPARISON.md. Tests: 75 total (6 new brand/theme
tests). Not built: SSO/OIDC, RBAC/multi-tenancy, horizontal scaling,
incoming WhatsApp webhook (roadmap, not silently half-built).

## v1.5.0 addendum — feature enhancements (2026-10-30)

Embeddable widget (`app/api/widget.py`, `app/widget/widget.js`):
public, opt-in, rate-limited, grounded-rag-only, no client overrides,
no API key, no debug payload, anonymous UUID sessions; JS syntax
checked with node --check and live-verified (widget.js 200, demo 200,
ingest done, widget chat grounded with citation). Also: conversation
search in the Chat sidebar, model load parameters (n_ctx/GPU/threads)
in the Knowledge Base page. Tests: 69 total (4 new widget tests).
Not built in this pass: incoming WhatsApp webhook (needs a public URL
and Meta verification, offered as a next step), user accounts/RBAC.

## v1.4.1 addendum — gap audit (2026-10-30)

Full re-audit of v1.4.0 (code read, not just tests): no TODOs, no
failing tests, prompt-injection wrapping, SSRF, auth, rate limiting,
backup, jobs and WhatsApp idempotency all already sound. Real gaps
found and fixed: frontend `.env` API-key loading; branding never
rendered on the Chat page (title/welcome/starters now shown, plus
starter and regenerate buttons); session rename/delete/export
UI (were API-only); URL re-index for extensionless URLs (saved file
now carries the fetched extension, re-index has a glob fallback and
parses by the saved suffix); `starter_questions` now a validated
setting. Tests: 65 total (3 new). Deliberately not built in this
pass: user accounts/RBAC/multi-tenancy, embeddable widget, runtime
theme switching (Streamlit limitation, documented in README).

## v1.4.0 addendum — URL ingestion (2026-10-30)

New `POST /api/v1/ingest/url` + Knowledge Base "Ingest from a URL"
(`app/rag/url_ingest.py`, `app/services/ingest_service.py:ingest_url`).
Security review, since the server fetches user-supplied URLs: SSRF
validation as documented in the module (scheme, credentials, literal
IP, DNS-resolved addresses, redirect re-validation, 5 MB cap,
supported types only); private fetch bypasses proxies
(`trust_env=False` for localhost/non-global IPs). Live-verified with
a local page (allow-private flag on for that test only): job done
with 1 chunk, grounded chat cited the full URL; default-mode refusal
of a private address is covered by unit/API tests, not by the live
server (which needed the flag on to serve the test page). Tests:
`tests/test_url_ingest.py` (8 tests; 62 total).

## v1.3.1 addendum — short-query WhatsApp link (2026-10-30)

Previously the wa.me link embedded the full escalation message, so a
long user question produced a long, unwieldy link. Now
`create_escalation` builds the link from `shorten_query()` (default
120 chars, word-boundary, setting `whatsapp_link_query_chars` 20–500,
exposed in Admin → WhatsApp Routing) while the stored `message` and
any Meta/Twilio send keep the full question. Regression test:
`test_wa_link_carries_short_query_not_full_question` (54 tests total).

## v1.3 addendum — "fix all" pass (2026-10-30)

Every §9 item fixable without changing the single-operator design is
now closed; the rest are verified or honestly re-stated below.

Fixed in v1.3 (each with a regression test in
`tests/test_v13_perfection.py` unless noted):
- KB strategy picker ignored → `api_client.upload_documents` now sends
  `strategy`; chunk-strategy validation corrected to the 4 implemented
  strategies (recursive/fixed/sentence/semantic) in both ingest and
  settings validation — v1.2 allowed 11, 7 of which silently fell back.
- API-key comparison → `hmac.compare_digest` (v1.2 used `!=`).
- Backup → SQLite backup API hot copy (was a live-file copy), zip now
  includes `BACKUP_README.txt` stating Chroma/uploads/models are NOT
  included; new offline `scripts/restore_backup.py` (refuses while the
  server answers on :8000 unless `--force`, keeps `app.db.bak-<ts>`).
- Admin backup download → server-side fetch + `st.download_button`
  (was a browser link to `BACKEND_URL`, unreachable as
  `http://backend:8000` in Docker).
- Model download → bounded `ThreadPoolExecutor(2)` (was unbounded threads).
- BM25 performance → corpus/BM25 cache keyed by per-collection write
  versions bumped on every add/delete (no TTL staleness possible).
- TLS → `scripts/make_cert.sh` (openssl, localhost, 365 days) +
  `run.py --ssl-cert/--ssl-key` + `SSL_CERTFILE/SSL_KEYFILE` in
  `main.run()`; health poll uses an unverified context for self-signed
  local certs (liveness only, not a trust decision).
- Dependencies → `requirements.lock` (pinned tested venv, core+dev;
  full extras excluded and documented) + pip-audit run: 17 findings in
  2 packages only. ChromaDB 1.5.9 (PYSEC-2026-311, -3813, -3814, -3815):
  all attack Chroma's HTTP server (`/api/v2/...`, `trust_remote_code`)
  or its RBAC provider. This app uses only `PersistentClient`
  in-process, never starts a Chroma server, never passes an
  embedding function or `trust_remote_code`, and never publishes a
  Chroma port — so these CVEs are not exploitable through this app.
  Mitigation recorded: keep it that way (do not add a Chroma server
  or a user-controlled embedding-function parameter). pip findings are
  build-tool tar-extraction issues on pip 24.0; Python 3.12 implements
  PEP 706 so the vulnerable fallback is not used, and the Dockerfile
  now upgrades pip before installing.
- Frontend robustness → Chat history 404 clears the stale session;
  KB/Data/Settings/Logs/Admin pages wrap backend calls and show a
  friendly error (including the API-key hint for /metrics and /logs)
  instead of a Streamlit traceback.
- Ingest data service → single service instance (was two `_service()`
  constructions in one call).

Verified in v1.3 (new, not claimed before):
- Real GGUF: Qwen/Qwen2.5-0.5B-Instruct-GGUF
  `qwen2.5-0.5b-instruct-q4_k_m.gguf` (491,400,032 bytes) downloaded,
  loaded via `POST /models/load` in 2.0s, generated "Hello! It's a
  pleasure to meet you." in 0.6s via the app's own runner, and answered
  a grounded RAG question via the API (backend
  `llama_cpp:<path>`, citation to prices.csv with price 42 in
  metadata, 1.98s, 10.1 tok/s). The model file was deleted after the
  test and is NOT in the zip (user downloads their own GGUF).
- Streamlit: backend + frontend both ran; frontend returned HTTP 200,
  backend health v1.3.0/ChromaDB. Browser E2E was skipped at the user's
  explicit choice because the browser tool rejects loopback URLs.
- Docker: no Docker binary exists in this VM, so compose could not be
  run here; `docker-compose.yml` was YAML-parsed successfully and the
  Dockerfile was reviewed (non-root, healthcheck, pip upgrade).
- Quality gate: `scripts/quality_gate.sh` PASSED (format, lint, mypy,
  53 tests, migration tests, live check).

Still not added, deliberately: user accounts, roles, and
multi-tenancy. Those are a product-design change, not bug fixes, and
building a half-baked version to claim "perfect" would be worse than
stating the limit. The verdict below is therefore unchanged in kind:
CONDITIONALLY READY for single-instance self-hosted use; NOT READY as
a public multi-user service.

Date: 2026-10-30. Auditor role: principal architect / full-stack / QA /
security / DevOps / DB / UX / reliability, as requested.
Scope: **only** `workspace/llama-rag-chatbot/` (v1.1, 30 tests) — no other
product line was touched, renamed, or merged.

## Executive summary

The v1.1 codebase was already a working, honestly-limited local-first app:
real ChromaDB, true streaming, WhatsApp no-answer routing, admin panel.
The audit found **no authentication bypass of the API-key check itself,
no SQL injection, and no fake-success path** — those held up under review.
What it did find was a set of real production gaps around the edges of
that core: unauthenticated metrics/logs, silent validation failures,
non-atomic chat recording, unbounded uploads and lists, a retryable
WhatsApp send, and a frontend session bug that broke multi-turn chat.
All P0/P1 items below are fixed, each with a regression test. The
remaining risks are deployment-shaped (single admin key, no user
accounts, no built-in TLS) and are stated plainly in §9, not hidden.

## 1. Stack as found (inspected, not assumed)

- Backend: FastAPI + Uvicorn, Pydantic v2, SQLAlchemy + SQLite (WAL),
  ChromaDB (persistent, cosine) with an in-memory fallback, llama.cpp
  (llama-cpp-python / llama-server / honest fallback_extract).
- Frontend: Streamlit multi-page (Chat, Knowledge Base, Data, Settings,
  Logs, Admin). No frontend auth of its own — it forwards `API_KEY`.
- Jobs: background threads (now a bounded pool) for ingest and model
  download, polled via `/ingest/jobs/{id}`. No external queue.
- Deployment: Dockerfile + docker-compose, `run.py` standalone launcher,
  `scripts/check.sh` live smoke test. No CI before this audit (added).

## 2. Quality scorecard (evidence, not assumption)

| Area | Status | Evidence |
|---|---|---|
| Architecture | PASS | Layered (api / services / rag / llm / db), no circular imports found; one seam added (rate limiter interface) for a future shared store. |
| Backend | PASS | 48/48 tests, ruff clean, mypy clean (42 files). |
| Frontend | PASS with limits | Session-picker + multi-turn bugs fixed; Streamlit pages compile; browser E2E not run in this VM (see §9). |
| Database | PASS | FK pragma ON, indexes for existing DBs, unique (collection, hash), atomic turns, job state machine. |
| API | PASS | Every route re-checked for method, auth, validation, status, pagination; see §4. |
| Authentication | PASS with limits | Single admin API key; /health public only. No user accounts by design — not a multi-user system. |
| Authorization | PASS with limits | Same single-key model; no per-user data, so no horizontal-access test applies. Hidden UI elements are server-enforced (all routes carry the dependency). |
| Security | PASS with limits | Headers, rate limit, magic headers, path guards, global error handler, secrets masked. No TLS in-app (reverse proxy required, §9). |
| Multi-tenancy | N/A | Single-tenant by design. Collections are namespaces, not tenants; no tenant claim is made anywhere. |
| Business logic | PASS | Retrieval evidence gate, strict mode, analytical whitelist (no eval/exec), WhatsApp send idempotency. |
| Data integrity | PASS | Atomic turns, job state machine, FK, dedup by hash + DB unique index. |
| Error handling | PASS | Global 500 handler (no stack/SQL/paths), request IDs, per-file job failures recorded. |
| Performance | PASS with limits | N+1 fixed for sessions, bounded embedding cache + worker pool, pagination. Full-corpus BM25 is O(corpus) by design — fine for KB scale, noted in §9. |
| Accessibility | PASS with limits | Streamlit provides labels/focus; no custom inaccessible widgets. No formal a11y audit run. |
| Responsive UI | PASS with limits | Streamlit layout; mobile behaviour not browser-tested here. |
| Integrations | PASS with limits | Meta/Twilio fail visibly when unconfigured; manual wa.me never claims sent. Live Meta/Twilio sends not tested (no credentials). |
| Background jobs | PASS | Bounded pool, state machine, per-file failure, retry via admin for WhatsApp. No dead-letter queue (jobs stay in `error` state, pollable). |
| Observability | PASS | Structured logs, request IDs, /health, /ready, /metrics (now auth-gated), /logs (auth-gated), audit log. |
| Testing | PASS | 48 tests (was 30), migration tests, live check, persistence + WhatsApp journeys. |
| Deployment | CONDITIONAL | Docker non-root + healthcheck, compose health dependency, CI added. Compose not run here; TLS via reverse proxy required. |
| Documentation | PASS | README/ARCHITECTURE updated for v1.2; this report; .env.example security notes. |

## 3. Defects fixed (P0 = critical, P1 = high, P2 = medium, P3 = low)

### P1 — /metrics and /logs were public even with API_KEY set
Root cause: all three health routes shared one unauthenticated router;
`require_api_key` special-cased only `/health`. Fix: `/health` stays
public (liveness, no data); `/metrics` and `/logs` now carry the
dependency. Test: `test_metrics_and_logs_require_api_key`.

### P1 — Chat turn was two separate commits
Root cause: `repo.add_message` committed per message. A crash between
them left an orphan user message with no answer. Fix:
`repo.add_conversation_turn` commits user + assistant in one
transaction with rollback. Test: `test_chat_records_atomic_turn`.

### P1 — WhatsApp send could double-send on retry
Root cause: `send_escalation` had no sent-state guard. Fix: status
`sent` returns `already_sent` without calling the provider; `failed`
remains retryable. Test: `test_whatsapp_already_sent_is_not_resent`.

### P1 — Uploads were fully buffered before the size check
Root cause: `await f.read()` with no cap, then `validate_upload`.
Fix: chunked 1 MB reads aborting at `max_upload_mb` (413); base64 data
ingest now also capped (it had no cap at all); magic headers enforced
(PDF `%PDF`, DOCX `PK`). Test: `test_magic_header_validation`,
`test_ingest_chunk_params_validated`.

### P1 — Model path traversal
Root cause: any absolute path was accepted by `LlamaRunner.load`.
Fix: resolved path must be under `models_dir` unless
`ALLOW_EXTERNAL_MODELS=1`; schema also rejects `..`. Test:
`test_model_path_traversal_rejected`.

### P1 — Job status could move backwards
Root cause: `update_job` allowed any transition. Fix: state machine
pending → running → done/error, terminal states terminal, same-status
idempotent. Test: `test_job_state_machine`.

### P1 — Unhandled errors could leak internals
Root cause: no global exception handler. Fix: `Exception` handler
returns generic 500 + request_id and logs the exception server-side;
HTTPException handling is untouched. Security headers added for all
API responses (nosniff, DENY, no-referrer, Permissions-Policy,
API-only CSP).

### P1 — No rate limiting on expensive endpoints
Root cause: none existed. Fix: per-IP fixed-window limiter on
`/chat`, `/ingest/*`, `/models/download` (default 1000/min,
`RATE_LIMIT_PER_MIN=0` disables, in-memory — single-instance only).
Test: `test_rate_limit_returns_429` (429 + Retry-After).

### P1 — Settings typos silently did nothing
Root cause: PUT /settings stored any key as-is. Fix: known keys are
type/range/allowed-value validated (400); unknown keys are still
stored (intentional extension point) but returned in `unknown_keys`.
Same validation on config import. Tests: settings validation pair.

### P1 — Frontend multi-turn chat was broken
Root cause (two bugs): session picker parsed IDs out of
`"title (id)"` labels (breaks on `(` in a title, collides on duplicate
titles), and the selection was not persisted, so every follow-up
started a new session. Fix: ID options + `format_func`, selection kept
in `st.session_state`, set from the chat result. Also: 401 now shows
"set the same API_KEY for the frontend" instead of a traceback.

### P2 — Unbounded lists, N+1, unbounded caches/threads
- Sessions list: N+1 (`len(s.messages)` per row) → one count query
  (`list_sessions_with_counts`); pagination added to sessions,
  documents, escalations, chunks (clamped).
- Ingest: unbounded daemon threads → `ThreadPoolExecutor(max_workers=4)`.
- Embedding cache: unbounded → cleared at 10,000 entries.
- Per-file job failure: whole job aborted on first bad file → per-file
  `failed` list, job `done` with partial results or `error` if nothing
  indexed.

### P2 — Database gaps
- SQLite FK enforcement was never enabled → `PRAGMA foreign_keys=ON`.
- New indexes did not reach existing DBs → `ensure_indexes()` on
  startup + `migrations/002_v12.sql` (apply after one startup, which
  creates v1.1 tables via `create_all`).
- No DB-level dedup → unique index on (collection, content_hash).
- No audit trail → `audit_log` table + `GET /admin/audit` (read-only),
  logged for settings changes, collection/document/session deletes,
  model load/unload, WhatsApp sends.

### P2 — Validation gaps
- Blank/whitespace chat messages, invalid mode, invalid collection
  names, bad chunk size/strategy, bad export format, bad model-download
  repo/filename — all now return 400/422 with a named reason.
- Startup config validation (`validate_config`): invalid backend,
  embedding kind, upload limit, port, rate limit, log level now fail
  fast instead of at first request.
- CORS: wildcard origin + credentials is unsafe → credentials forced
  off when `*` is configured.
- Startup warning when binding a non-loopback host with no API key.

### P3 — Cleanups
- `on_event` startup → lifespan handler (removes deprecation warnings).
- Dockerfile: silent fallback to core-only install removed (a failed
  full install must fail the build), non-root user (uid 1000),
  HEALTHCHECK, `.dockerignore`.
- Compose: healthcheck, frontend waits for healthy backend, restart
  policies, API_KEY comment.
- CI added (`.github/workflows/ci.yml`: ruff, format check, mypy,
  pytest, compileall; pip-audit as a non-blocking report job).
- Quality gate script: `scripts/quality_gate.sh`.

## 4. API audit summary

Re-checked every route (method, auth, validation, status, pagination):
chat (incl. stream/cancel), models, ingest (documents/data/jobs),
collections, sessions (incl. search/export), settings/presets,
WhatsApp (mappings/escalations/send/settings), admin (feedback,
analytics, audit, config, backup, chunks, document delete/reindex,
templates, model download), health/metrics/logs, ready, root.
No route was found missing the API-key dependency except the
metrics/logs case above. No route returns passwords, tokens, or full
secrets (masking verified in tests and in config export/backup).
No raw SQL with user input (SQLAlchemy ORM + one `SELECT 1` readiness
probe, no parameters). No `eval`/`exec` anywhere in the app code.

## 5. Security findings (beyond §3)

- SQL injection: none found (ORM, parameterised).
- XSS: Streamlit renders messages with `st.markdown` (no
  `unsafe_allow_html` in the app); backend returns JSON, not HTML.
- CSRF: API is JSON-only with an API-key header (not cookie auth), so
  browser CSRF is not an applicable vector; Streamlit itself has no
  auth and must not be exposed publicly without a proxy.
- SSRF: model download validates repo/filename; WhatsApp provider URLs
  are fixed hosts (graph.facebook.com, api.twilio.com) with no
  user-controlled host. Llama-server URL is operator-configured.
- File handling: extension allow-list + size cap + magic headers +
  sanitised filenames + uploads confined to `data_store/uploads`.
- Secrets: none hardcoded; `.env.example` documents them; tokens are
  masked in every API response and in backup/export.
- Dependencies: no lock file (pip-audit job added instead). Pinning is
  a documented follow-up, not claimed as done.

## 6. Test results (actual counts)

- `pytest -q`: **48 passed** (was 30; +16 production-audit tests,
  +2 migration tests). No tests disabled, deleted, or mocked to pass.
- `ruff check`: clean. `ruff format --check`: clean (63 files).
- `mypy app`: clean (42 source files).
- `scripts/check.sh`: PASSED — health (chromadb, v1.2.0), CSV ingest,
  grounded chat with citations, strict refusal, settings without restart.
- Persistence journey (manual, port 8903): ingest CSV, stop, restart,
  grounded chat still cited the same file — PASS.
- WhatsApp journey (manual, port 8904): routing on + mapping →
  strict out-of-scope question → escalation `pending_manual` with a
  working wa.me link, never marked sent — PASS.
- Migration journey: 001 SQL → startup create_all → 002 SQL →
  create session — PASS (tests/test_migrations.py).
- Not run here (stated, not claimed): Streamlit browser E2E,
  docker-compose build/run, live Meta/Twilio sends, a real GGUF load.
  These need Vu's machine / credentials / model file.

## 7. Files changed

- `app/main.py` — security headers, rate-limit middleware, global
  error handler, CORS credentials fix, lifespan startup, /ready,
  version from `__version__`, startup validation + warning.
- `app/core/security.py` — auth gap fix, magic headers, RateLimiter.
- `app/core/config.py` — `rate_limit_per_min`, `allow_external_models`,
  `validate_config`.
- `app/core/settings_validation.py` — NEW settings schema/validator.
- `app/api/health.py` — metrics/logs now auth-gated.
- `app/api/settings.py`, `app/api/admin.py` — settings validation,
  audit endpoint, config-import validation, pagination clamps,
  delete audit, model-download validation.
- `app/api/schemas.py` — blank-message, mode, collection, model-path,
  filename, comment-length validation.
- `app/api/ingest.py` — chunked reads, magic headers, chunk params,
  base64 size cap + strict base64.
- `app/api/collections.py`, `app/api/sessions.py`,
  `app/api/whatsapp.py`, `app/api/models.py` — pagination, audit,
  export-format validation, model load/unload audit + error mapping.
- `app/db/models.py` — indexes, Document unique constraint, AuditLog.
- `app/db/repo.py` — FK pragma, ensure_indexes, count query, atomic
  turn, job state machine, audit helpers.
- `app/db/migrations/002_v12.sql` — NEW.
- `app/llm/runner.py` — model path guard.
- `app/services/whatsapp.py` — already-sent idempotency, empty-number guard.
- `app/services/ingest_service.py` — bounded pool, per-file failures.
- `app/services/chat_service.py` — atomic recording, uploads-dir
  confinement for analytical sources.
- `app/rag/embeddings.py` — bounded cache.
- `frontend/app.py` — session picker, session persistence, 401 message,
  feedback error handling.
- `Dockerfile`, `docker-compose.yml`, `.dockerignore`,
  `.github/workflows/ci.yml`, `scripts/quality_gate.sh` — deployment/CI.
- `app/__init__.py`, `pyproject.toml` — version 1.2.0.
- `tests/test_production_audit.py`, `tests/test_migrations.py` — NEW.
- `README.md`, `ARCHITECTURE.md`, this report — documentation.

## 8. Production readiness

**Verdict: CONDITIONALLY READY** — for single-instance, self-hosted
use behind a TLS reverse proxy, with `API_KEY` set on both backend and
frontend, by one operator / small trusted team. It is **NOT READY** as
a public, multi-user, or multi-tenant service: there are no user
accounts, roles, or tenant isolation, and that is by design, not an
oversight to be papered over.

Deployment checklist before exposing it beyond localhost:
1. `cp .env.example .env`, set a strong `API_KEY`, and set the same
   key for the frontend (compose already wires it via env_file).
2. Put both ports behind a reverse proxy with TLS (no TLS in-app).
3. For Docker volumes, ensure host `models/` and `data_store/` are
   writable by uid 1000 (new non-root image user).
4. Back up `data_store/` (SQLite + Chroma) — `GET /admin/backup`
   covers settings + DB, not the Chroma directory.
5. Download a GGUF into `models/` and load it from the UI; until then
   answers come from `fallback_extract` (honest, cited, not an LLM).

## 9. Remaining issues (intentionally left, with reasons)

- No user accounts / RBAC / multi-tenancy: out of scope for a
  single-operator local app; adding it would be a new product decision,
  not a bug fix. Do not deploy it as a public service on the strength
  of this audit.
- No built-in TLS: standard for this stack; reverse proxy is the
  documented route (as with the other self-hosted apps in this line).
- Rate limiter is per-process in-memory: correct for one instance,
  wrong for replicas — the interface is the seam for a Redis store.
- Full-corpus BM25 loads all chunks per query: acceptable for KB
  scale; a very large corpus will need a BM25 index service.
- No dependency lock file / pinned versions: pip-audit CI job added;
  pinning + `pip-audit` gating is a follow-up, not claimed done.
- Streamlit browser E2E, docker-compose run, live Meta/Twilio sends,
  and real GGUF load were not run in this environment — they need
  Vu's machine, credentials, and a model file, and are listed as the
  remaining verification steps, not as passes.

## 10. Addendum — v1.7.0 production audit (2026-10-31)

Scope: the whole codebase, run as two read-only audit passes
(security/API/auth; database/integrity/concurrency/jobs/backup)
plus the auditor's own checks of frontend flows, config and
deployment. Every finding below was verified against code before
fixing; nothing was fixed on a reviewer's word alone. One
live-check failure during the audit was environmental, not app
code: /tmp in this VM is a shared 512 MB tmpfs that filled with
~1,367 pytest scratch dirs from many runs, so check.sh failed
with "database or disk is full" creating its test DB. Nothing
else's scratch was deleted; check.sh now honours CHECK_DIR and
passes with workspace scratch. That /tmp fragility is itself a
finding: backup temp files previously also used system /tmp and
now go beside the data dir.

### Bugs fixed, with root cause and regression test

- **P0 restore could corrupt a live database**
  (scripts/restore_backup.py): guard checked only :8000, target
  was always ./data_store/app.db, and the live file was truncated
  in place and streamed into, so a crash mid-copy left a torn DB.
  Fix: write to a temp file in the same directory and atomically
  rename over the target; --db-path targets a custom DATABASE_URL;
  docstring states the :8000 guard's limit. Regression: none
  automated for restore (script-level, offline); verified by
  reading the new code path and by the backup test below.
- **P1 data ingest created no Document row**
  (app/services/ingest_service.py): file/URL ingest upserted a
  Document, data ingest only indexed chunks and registered a
  DataSource. Documents list, collection counts and per-document
  delete therefore silently omitted every CSV/JSON ingest. Fix:
  ingest_data_documents now upserts the same registry row (hash
  of indexed texts, filename as source). Test:
  test_data_ingest_registers_document_row (also asserts delete
  works). Re-index for a data document still returns 409 via the
  generic upload path — its row rendering needs the original
  column mapping, which is not persisted; documented, not hidden.
- **P1 vector delete failure swallowed, DB row deleted anyway**
  (app/rag/vectorstore.py): delete_where/delete_collection and
  add's pre-delete caught all exceptions, so a Chroma failure left
  retrievable orphan vectors nothing could delete again. Fix: a
  missing collection is still a benign no-op, but a real delete
  failure now propagates, so the admin delete route (vector first,
  DB second) keeps the DB row on failure. No new test (Chroma
  failure injection is not in the test harness); code path
  verified by reading the route order.
- **P1 check-then-insert races → 500 + poisoned session**
  (repo.upsert_document, identity_service.resolve_identity,
  ingest per-file loop): concurrent ingests/identities both
  missed, loser hit IntegrityError with no rollback, later work
  failed with PendingRollbackError. Fix: catch IntegrityError,
  roll back, re-read the winner's row and update/fill it.
  Identity identifiers are now also protected by partial unique
  indexes (login/phone/email/employee, empty excluded) in
  ensure_indexes, so a phone-first and email-first visit for one
  person cannot form two split identities. Tests:
  test_identity_phone_uniqueness_and_session_counts_single_query.
- **P1 session delete/prune orphaned Feedback/Escalation**
  (models: plain-string session_id, no FK): analytics kept
  counting them. Fix: delete_session and prune delete them
  explicitly (prune batched by session ids). Test:
  test_session_delete_clears_feedback_and_escalation.
- **P1 read-only key could download the raw database backup**
  (app/core/security.py, app/api/admin.py): readonly was allowed
  for any GET, and the backup zip contains the unmasked app.db.
  Fix: new require_main_api_key dependency on GET /admin/backup
  (403 for readonly). Other readonly GETs are authorised reads
  by an operator-issued key, not a bypass — stated as such.
  Test: test_backup_requires_main_key_not_readonly.
- **P1 preset-apply / config-import leaked secrets**
  (app/api/settings.py, app/api/admin.py): both returned
  set_settings raw, unlike GET/PUT settings which mask. Fix:
  both now return mask_settings. Test:
  test_preset_apply_and_config_import_mask_secrets.
- **P1 migration failure was silent; upgraded DBs diverged**
  (repo._ensure_identity_column, ensure_indexes): except: pass
  hid ALTER failures, and upgraded DBs got no identity_id index.
  Fix: failure is now logged as a warning, and ensure_indexes
  adds ix_sessions_identity_id. SQLite ALTER still cannot add
  the FK a fresh DB gets — documented limitation.
- **P1 jobs could stay 'running' forever, invisibly**
  (repo, app/api/ingest.py, app/api/admin.py): no list, retry or
  cancel, no heartbeat. Fix (operator-initiated, not automatic,
  so a long legitimate ingest is never killed by surprise):
  GET /ingest/jobs (status filter) and POST
  /admin/maintenance/reap-jobs {max_age_hours, default 24}.
  Test: test_jobs_list_and_stale_reaper.
- **P1 identity N+1 + broken search pagination**
  (app/api/identities.py, repo): list ran one COUNT per identity
  (up to 200), detail ran len(s.messages) per session, search
  ignored offset. Fix: list_identities_with_counts and
  identity_sessions_with_counts are single GROUP BY queries;
  search takes offset. Tests: test_identity_search_pagination_offset
  and the counts assertion in the uniqueness test.
- **P2 SQL pagination for documents/escalations; GROUP BY counts**
  (repo, collections/whatsapp routes): both loaded every row and
  sliced in Python. Now paginated in SQL; collection counts are
  one GROUP BY. Tests: test_documents_pagination_sql_and_collection_counts,
  test_escalations_pagination_honoured. The chunks endpoint still
  loads the full corpus via vectorstore.get_all — inherent to
  that store API, not claimed fixed.
- **P2 widget bypassed identity_required; session hijack**
  (app/api/widget.py): widget ignored identity_required, and any
  caller-supplied session_id was adopted. Fix: widget enforces
  identity_required on new widget sessions, and only continues
  sessions titled "Widget chat" (operator sessions get a fresh
  widget session). Residual: widget sessions are public-visitor
  sessions — a guessed widget id can pollute that visitor's
  session, but the widget never returns history. Test:
  test_widget_honours_identity_required_and_widget_only_sessions.
- **P2 URL fetch buffered the whole body before its 5 MB cap**
  (app/rag/url_ingest.py): httpx.get downloaded fully, then
  iter_bytes checked the cap. Fix: _get now streams via
  httpx.Client.send(stream=True) with a wrapper holding the
  client open, and fetch_url closes the response (including on
  redirect and cap errors). Tests: existing test_url_ingest.py
  (monkeypatched doubles use the same surface) all pass.
- **P2 preset validation bypass; collection validation gaps**
  (app/api/settings.py, schemas.py, ingest.py): apply_preset
  skipped validate_patch; data/form ingest accepted any
  collection string. Fix: apply_preset validates (400 on bad,
  unknown_keys listed, matching PUT); data ingest and form
  documents ingest enforce ^[A-Za-z0-9_-]+$. Test:
  test_data_ingest_rejects_bad_collection_name; bundled presets
  all validate cleanly.
- **P2 SQLite concurrency unconfigured; backup not standalone**
  (repo, admin backup): no WAL/busy_timeout, so concurrent
  writers hit "database is locked" immediately; and with WAL on,
  a backup copy in WAL mode is not standalone (no -wal in the
  zip, deserialize/restore lose frames — caught by
  test_backup_includes_readme_and_valid_db). Fix: PRAGMA
  journal_mode=WAL + busy_timeout=5000 on connect; backup
  checkpoints the copy to DELETE mode before zipping. Backup
  temp file now goes beside the data dir, not system /tmp.
- **P2 frontend mid-stream failure** (frontend/app.py): a backend
  failure during streaming raised a raw Streamlit traceback and
  silently dropped the question (turns are atomic, so nothing was
  recorded). Fix: try/except around the stream, visible error,
  partial answer kept, caption "turn was not saved".
- **P2 security headers on 429** (app/main.py): rate-limit
  responses lacked Referrer-Policy/Permissions-Policy. Fixed for
  consistency. Test: security-headers test covers success + 404;
  429 header parity verified by reading the handler.

### Security findings adjudicated, not all fixed

- **No P0 unauthenticated RCE/auth bypass found** when API_KEY is
  set and widget chat is off. Route-auth map verified
  router-by-router: every /api/v1 router except health/widget
  carries Depends(require_api_key); /health is public by design
  (liveness only), /metrics and /logs require the key, /ready and
  / return only a status/name, /docs schema is unauthenticated
  (FastAPI default, P3, schema only).
- **Unauthenticated-by-default when API_KEY is empty (P1,
  accepted design, documented):** require_api_key returns
  immediately if no key is set. This is the local-first design,
  but it means the app must never be exposed without a key, and
  the Streamlit frontend (no login of its own, holds the operator
  key server-side) must never be exposed publicly either: bind
  8501 to localhost or put it behind VPN/reverse-proxy auth.
  Identity lookup in the frontend can read another person's
  sessions if the operator UI is reachable — that is the same
  trust boundary, not a separate bypass, and identity creation
  has no proof-of-control by design (operator captures at the
  desk, not self-service over the internet).
- **DNS-rebinding TOCTOU in URL ingest (P1, residual):** httpx
  re-resolves at fetch time, so the earlier docstring claim that
  the hole was closed was false and is corrected. Practical risk
  is low (requires API key + attacker-controlled DNS for a domain
  the operator chooses to ingest); a full fix needs IP-pinned
  connections with SNI handling, which httpx does not offer
  cleanly — not attempted, not claimed.
- **CORS is not access control for widget chat (P2, documented):**
  any non-browser caller can call /widget/chat regardless of
  CORS_ORIGINS when it is enabled; the widget's protection is the
  opt-in flag, the per-IP rate limit, grounded-rag-only mode and
  ignored client overrides. Widget chat can also query any
  collection (no widget allowlist) and create identities
  unauthenticated — by design for a public widget, stated here.
- **Prompt-injection mitigation is narrow (P2, documented):**
  context is wrapped in <retrieved> and a few instruction-like
  line patterns are stripped; other phrasings are not. Impact is
  answer manipulation via a malicious KB document, not RCE.
- **Rate limiting is narrow and proxy-blind (P2, documented):**
  only chat/ingest/model-download/widget-chat are limited, keyed
  on client IP with no X-Forwarded-For handling; /identities,
  /admin/* (including backup/prune) and /whatsapp send are not
  limited. Correct for a single instance behind no proxy; wrong
  for a shared deployment.
- **Clean, verified:** no SQL injection (ORM + static DDL only),
  no path traversal (safe_filename + model-load guard +
  upload confinement), no zip slip (restore only opens app.db),
  magic-header upload checks, no hardcoded credentials, no stack
  or SQL leakage in 500s (generic handler + request_id), secrets
  masked on all normal read paths (GET settings, WhatsApp
  settings, config export), CSRF not applicable (header auth,
  no cookies) modulo the CORS caveat above.

### Architecture changes

- No schema change in this audit pass (migrations are additive
  indexes/columns only; the identity table and sessions.identity_id
  column are v1.7, not audit changes).
- New dependencies: require_main_api_key (backup only),
  list_identities_with_counts / identity_sessions_with_counts
  (single-query counts), list_jobs / reap_stale_jobs, partial
  unique identity indexes, WAL + busy_timeout pragmas,
  _StreamedResponse wrapper for URL fetch.
- No feature removed, no validation weakened. Where a fix was
  not attempted (DNS rebinding, multi-replica rate limiting,
  per-user RBAC, SSO, horizontal scaling, incoming WhatsApp
  webhook, data-document re-index), it is listed as remaining,
  not silently dropped.

### Test results (v1.7.0)

- pytest: **96 passed** (was 84 before the audit; +12 audit
  regression tests across test_production_audit.py, plus
  test_url_ingest.py still green).
- ruff check: clean. ruff format --check: clean. mypy app:
  clean (48 source files). node --check app/widget/widget.js:
  clean.
- scripts/check.sh (CHECK_DIR=workspace scratch, port 8902):
  **CHECK PASSED** (strict refusal + settings smoke tests).
- Live journey (port 8914, fresh DB): identity create → lookup
  by email only → data ingest → documents list now shows the
  data document → jobs list shows the job done. Streamlit
  frontend HTTP 200 (port 8507).
- Quality gate: scripts/quality_gate.sh runs the same suite +
  lint/type checks; all green in this pass.

### Verdict

**CONDITIONALLY READY** for single-instance self-hosted use
behind TLS (reverse proxy) with API_KEY set, and with the
frontend bound to localhost or behind VPN/proxy auth. NOT ready
as a public multi-user service: no SSO/OIDC, no per-user RBAC,
no multi-tenancy, no horizontal scaling, no incoming WhatsApp
webhook — all by design, not by omission in this audit. Still
owed on Vu's machine/credentials: docker-compose run (no Docker
binary in this VM), Streamlit browser E2E (Vu chose to skip;
the browser tool rejects loopback URLs), live Meta/Twilio
WhatsApp sends, one public-URL ingestion test (public fetch was
never verified from this VM because its egress proxy breaks
httpx), and a real GGUF load for this release (last verified
in v1.3).
