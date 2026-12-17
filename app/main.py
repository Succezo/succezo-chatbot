"""FastAPI application: versioned routers, CORS, request IDs, error mapping.

Run:  uvicorn app.main:app --port 8000
Docs: http://127.0.0.1:8000/docs  (OpenAPI, enabled by default)

Security posture (single-instance, local-first by design):
- /health is public (liveness only, no data). /metrics and /logs require
  the API key when one is configured (v1.1 exposed them publicly).
- When API_KEY is set, every other /api/v1 route requires X-API-Key.
  When it is unset, the app is unauthenticated and must stay on
  localhost or behind a reverse proxy that provides auth + TLS.
  Startup logs a loud warning if it binds a non-loopback host with no key.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text as sql_text

from app import __version__
from app.api import (
    admin,
    chat,
    collections,
    health,
    identities,
    ingest,
    models,
    sessions,
    settings,
    whatsapp,
    widget,
)
from app.core.brand import BRAND, PRODUCT, SERVER_HEADER
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import new_request_id, setup_logging
from app.core.security import RATE_LIMITER
from app.db import repo

logger = setup_logging()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    startup()
    yield


app = FastAPI(
    title=PRODUCT,
    version=__version__,
    description="Succezo enterprise RAG chatbot — local-first. See /docs for OpenAPI.",
    lifespan=lifespan,
)

_RATE_LIMITED_PREFIXES = (
    "/api/v1/chat",
    "/api/v1/ingest",
    "/api/v1/models/download",
    "/api/v1/widget/chat",
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    rid = new_request_id()
    logger.info("request %s %s", request.method, request.url.path, extra={"request_id": rid})
    if request.url.path.startswith("/api/v1"):
        from app.api.health import _REQUESTS

        _REQUESTS["count"] += 1
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Brand"] = BRAND
    response.headers["Server"] = f"{SERVER_HEADER}/{__version__}"
    # Security headers. CSP is API-only: FastAPI's /docs needs its own
    # JS/CSS, so applying default-src 'none' globally would break /docs.
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/v1"):
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    if any(path.startswith(p) for p in _RATE_LIMITED_PREFIXES):
        try:
            limit = get_settings().rate_limit_per_min
        except Exception:
            limit = 0
        ip = request.client.host if request.client else "unknown"
        if not RATE_LIMITER.check(ip, limit):
            return JSONResponse(
                status_code=429,
                content={"error": "Rate limit exceeded. Retry later."},
                headers={
                    "Retry-After": "60",
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer",
                    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                },
            )
    return await call_next(request)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.message})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    """Never leak stack traces, SQL errors or paths to clients (P1).
    HTTPException is handled by FastAPI itself and is not caught here."""
    rid = new_request_id()
    logger.error("unhandled error %s %s: %r", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500, content={"error": "Internal server error", "request_id": rid}
    )


def startup() -> None:
    s = get_settings()
    s.validate_config()
    repo.init_db(s.database_url)
    repo.ensure_indexes()
    if not s.api_key and s.api_host not in ("127.0.0.1", "localhost", "::1"):
        logger.warning(
            "SECURITY: API_KEY is unset and api_host=%s is not loopback. "
            "Set API_KEY (and the same key for the frontend) or put the app "
            "behind a reverse proxy with auth + TLS before exposing it.",
            s.api_host,
        )
    logger.info("database ready: %s", s.database_url)


@app.get("/ready")
def ready() -> dict:
    """Readiness: DB must answer. Liveness stays on /health (no DB touch
    beyond what health already does)."""
    db = repo.get_session()
    try:
        db.execute(sql_text("SELECT 1"))
        return {"status": "ready"}
    finally:
        db.close()


s = get_settings()
_cors = s.cors_list()
# Credentials + wildcard origin is unsafe and browsers reject it anyway:
# if the operator configured "*", credentials must be off.
_credentials = True if "*" not in _cors else False
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors,
    allow_credentials=_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router, prefix in (
    (health.router, "/api/v1"),
    (chat.router, "/api/v1"),
    (models.router, "/api/v1"),
    (ingest.router, "/api/v1"),
    (collections.router, "/api/v1"),
    (sessions.router, "/api/v1"),
    (identities.router, "/api/v1"),
    (settings.router, "/api/v1"),
    (whatsapp.router, "/api/v1"),
    (admin.router, "/api/v1"),
    (widget.router, "/api/v1"),
):
    app.include_router(router, prefix=prefix)


@app.get("/")
def root() -> dict:
    return {"service": "llama-rag-chatbot", "docs": "/docs", "api": "/api/v1"}


def run() -> None:
    import os

    import uvicorn

    st = get_settings()
    uvicorn.run(
        app,
        host=st.api_host,
        port=st.api_port,
        ssl_certfile=os.environ.get("SSL_CERTFILE") or None,
        ssl_keyfile=os.environ.get("SSL_KEYFILE") or None,
    )
