# Enterprise comparison — Succezo RAG Chatbot vs the enterprise field

Honest scope note first: this is a **capability comparison, not a
benchmark**. The "typical enterprise platform" column summarises what
self-hosted enterprise RAG products in this class (Dify, RAGFlow,
Open WebUI, AnythingLLM, Flowise and similar) commonly offer. It is
not a claim that any one of them offers every item, and no live
instance of those products was tested to write it. The Succezo column
is what this codebase actually does, verified by its own test suite.

## Verdict

Succezo RAG Chatbot is **enterprise-grade for single-instance,
self-hosted use** (one operator team, one backend, behind TLS, with
`API_KEY` set). It is **not** yet a multi-tenant SaaS: no SSO/OIDC,
no per-user RBAC, no tenant isolation. Those are listed as remaining
gaps below, not papered over — building them would change the
product's design from single-operator to multi-user, and that needs
a deliberate decision, not a silent half-implementation.

## Capability table

| Enterprise capability | Typical enterprise platform | Succezo (this build) |
|---|---|---|
| Local-first / self-hosted, no data leaves the box | Yes | Yes — llama.cpp + ChromaDB in-process, SQLite |
| Multi-format KB (PDF/DOCX/HTML/TXT/MD + CSV/JSON/JSONL) | Yes | Yes, with chunk viewer, per-doc delete/re-index |
| URL ingestion with SSRF protection | Varies | Yes — private-IP/DNS/redirect re-validation, 5 MB cap |
| Hybrid retrieval (BM25 + vector, RRF, MMR, rerank) | Yes | Yes, with citations on every grounded answer |
| Strict grounded mode (refuse out-of-scope) | Yes | Yes — `rag_strict`, with a visible refusal, not a hallucination |
| Model hot-swap, tone/temperature/presets | Yes | Yes, including load parameters (n_ctx/GPU/threads) |
| Embeddable widget for other websites | Yes | Yes — opt-in, grounded-only, rate-limited, no API key in the snippet |
| WhatsApp escalation when no answer | Varies | Yes — Meta/Twilio/manual wa.me, short query on the link, idempotent |
| API-key auth, security headers, rate limiting | Yes | Yes, plus a **read-only API key** (GET only, writes 403) in v1.6 |
| Audit trail | Yes | Yes — `/admin/audit`, including the new prune action |
| Backup / restore, config export/import | Yes | Yes — hot-copy SQLite backup, offline restore script |
| Data retention / pruning | Yes | **New in v1.6** — `POST /admin/maintenance/prune-sessions` (days) |
| Branding + theme customisation | Yes | **New in v1.6** — Succezo brand from one source (`app/core/brand.py`), dark (default) / light / system, accents navy / peacock / sunrise / Succezo blend, density, motion, all stored as settings |
| Premium UI: contrast-isolated surfaces, animations, motion-graphics feel | Varies | **New in v1.6** — three-step surfaces, serif wordmark, gradient brand rule with slow sheen, card rise, message fade-slide, `prefers-reduced-motion` honoured |
| Observability (health/metrics/logs) | Yes | Yes — `/health` (now branded), `/metrics`, `/logs`, request IDs |
| SSO / OIDC, SAML | Yes | **Gap — not built.** API key only. See roadmap. |
| Per-user RBAC / multi-tenancy | Yes | **Gap — not built.** Single-operator by design. See roadmap. |
| Horizontal scaling / HA | Yes (cluster) | **Gap — single instance.** SQLite + in-process Chroma; scale by running one instance per team, not by clustering. |
| Incoming WhatsApp webhook (two-way) | Varies | **Gap — not built.** Outgoing escalation only; needs a public URL + Meta verification. |
| Browser E2E, Docker compose run, live Meta/Twilio sends | N/A | Still owed on the operator's machine/credentials (see README). |

## Gaps closed in v1.6 (this release)

1. **Brand identity, blended not bolted on.** `app/core/brand.py`
   is the single source; the API title, `/health` brand/product/
   tagline, `Server`/`X-Brand` headers, Streamlit wordmark and
   footer, widget defaults and docs all read from it (the two
   surfaces that cannot import Python — `frontend/theme.py`, which
   loads `brand.py` from disk, and `widget.js`, which mirrors its
   defaults — say so in a comment). Default app title and welcome
   are now Succezo; the operator can still rename the title in
   Settings/Admin, but the Succezo wordmark and footer stay.
2. **Fullest theme customisation that Streamlit honestly supports.**
   Mode, accent, density and motion are real settings (validated,
   stored in the DB, applied on every page via one shared
   `frontend/theme.py`). A limitation is stated plainly: Streamlit
   themes are normally fixed at startup via `config.toml`; this
   implementation uses injected CSS, which is why "system" mode
   works through `prefers-color-scheme` and why the theme bar can
   change the look without a restart. It does not restyle Streamlit's
   own native widgets beyond what CSS can reach.
3. **Least-privilege access.** Read-only API key (above).
4. **Retention.** Session pruning (above), audit-logged.

## Roadmap (deliberately not built here)

- SSO/OIDC login + per-user roles + tenant-scoped collections.
  Requires a user table, password/IdP handling, session cookies and
  a migration of every route's auth — a design change, not a patch.
- Horizontal scaling: Postgres + external vector store + a job
  queue, replacing SQLite/in-process Chroma.
- Incoming WhatsApp webhook with signature verification.
- Automated browser E2E (Playwright) in CI.

## How to deploy it as an enterprise instance today

1. Behind TLS (built-in `--ssl-cert/--ssl-key` or a reverse proxy).
2. `API_KEY` set; `READONLY_API_KEY` set for monitors/dashboards.
3. `CORS_ORIGINS` limited to your Streamlit + website origins.
4. `WIDGET_PUBLIC_CHAT_ENABLED=1` only if you want public widget
   chat, and only with the widget's rate limit left on.
5. Nightly backup via `/admin/backup`; prune sessions on a schedule
   via `/admin/maintenance/prune-sessions` (e.g. 90 days).
6. Keep the model, Chroma and uploads directories out of the
   backup's scope note in mind: the backup covers settings + SQLite
   only — back up `data_store/` and `models/` at the filesystem
   level (see `BACKUP_README.txt` in the backup zip).
