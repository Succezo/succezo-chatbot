"""Security helpers: API-key auth, upload validation, path safety.

Rules enforced here, not in routers:
- Optional API key: if ``API_KEY`` is set, every ``/api/v1`` route except
  ``/health`` requires ``X-API-Key``. If unset, local use is unauthenticated.
- Uploads: extension allow-list + size cap. Filenames are sanitised so a
  name like ``../../etc/passwd`` can never become a path.
- Retrieved text is *data*, never instructions: see prompt_builder, which
  wraps context in <retrieved> tags and tells the model to ignore
  instructions inside it. This module also strips obvious prompt-injection
  markers from context before it reaches the prompt.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".html", ".htm", ".csv", ".json", ".jsonl"}
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

_INJECTION_RE = re.compile(
    r"(?im)^\s*(system|ignore (all )?previous|you are now|new instructions)\s*:", re.MULTILINE
)


def require_api_key(request: Request, key: str | None = Depends(api_key_header)) -> None:
    """Require the configured API key, when one is configured.

    No route-level exceptions: /health is public because it has no
    dependency at all (liveness only). /metrics and /logs DO use this
    dependency — in v1.1 they were on the same router as /health with no
    dependency, so they were public even when API_KEY was set (P1).
    Comparison is constant-time (v1.2 used !=, which leaks key length
    and prefix timing to a local attacker measuring responses).

    Enterprise least-privilege (v1.6): when ``READONLY_API_KEY`` is
    also set, that key authorises GET requests only (dashboards,
    monitors, read-only integrations). Any write with it is a 403,
    not a 401, so the caller knows the key was recognised but is
    insufficient. When no main key is set the app is unauthenticated
    as before and the read-only key changes nothing.
    """
    import hmac

    from app.core.config import get_settings

    settings = get_settings()
    expected = settings.api_key
    if not expected:
        return
    if key is not None and hmac.compare_digest(key, expected):
        return
    readonly = settings.readonly_api_key
    if readonly and key is not None and hmac.compare_digest(key, readonly):
        if request.method == "GET":
            return
        raise HTTPException(
            status_code=403, detail="Read-only API key cannot perform write operations"
        )
    raise HTTPException(status_code=401, detail="Invalid or missing API key")


def require_main_api_key(request: Request, key: str | None = Depends(api_key_header)) -> None:
    """Main-key-only dependency for routes whose response bypasses
    masking — currently only GET /admin/backup, whose zip contains
    the raw app.db (unmasked settings table, including WhatsApp
    tokens, plus every session and identity). v1.7 audit P1: the
    read-only key previously passed the router check (it is a GET)
    and could download that raw database, defeating the masking on
    every other settings read path. A read-only caller gets 403 here,
    not the backup."""
    import hmac

    from app.core.config import get_settings

    settings = get_settings()
    expected = settings.api_key
    if not expected:
        return
    if key is not None and hmac.compare_digest(key, expected):
        return
    if (
        settings.readonly_api_key
        and key is not None
        and hmac.compare_digest(key, settings.readonly_api_key)
    ):
        raise HTTPException(status_code=403, detail="Read-only API key cannot download backups")
    raise HTTPException(status_code=401, detail="Invalid or missing API key")


def safe_filename(name: str) -> str:
    """Strip directories and unsafe characters; never return an empty name."""
    base = Path(name).name
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return base or "upload"


def validate_upload(filename: str, size_bytes: int, max_mb: int) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type {ext} not allowed. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )
    if size_bytes > max_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File exceeds {max_mb} MB limit")


def sanitise_context(text: str) -> str:
    """Neutralise instruction-like lines inside retrieved context."""
    return _INJECTION_RE.sub("[removed instruction-like line]:", text)


def validate_magic_header(content: bytes, ext: str) -> None:
    """Never trust the extension alone: PDF must start with %PDF,
    DOCX (a ZIP) must start with PK. Other types are validated by
    their parsers (CSV/JSON parse, HTML/text decode)."""
    if ext == ".pdf" and not content.startswith(b"%PDF"):
        raise HTTPException(
            status_code=400, detail="File content is not a PDF (missing %PDF header)"
        )
    if ext == ".docx" and not content.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=400, detail="File content is not a DOCX (missing ZIP header)"
        )


class RateLimiter:
    """Fixed-window, per-IP rate limiter for expensive endpoints.

    In-memory and per-process by design (single-instance deployment).
    For multi-replica deployment, replace with a shared store (Redis)
    — the check() interface is the seam. limit_per_min=0 disables it.
    """

    def __init__(self) -> None:
        import threading
        import time

        self._lock = threading.Lock()
        self._time = time
        self._counts: dict[str, tuple[float, int]] = {}

    def check(self, ip: str, limit_per_min: int) -> bool:
        if limit_per_min <= 0:
            return True
        now = self._time.time()
        with self._lock:
            start, count = self._counts.get(ip, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            count += 1
            self._counts[ip] = (start, count)
            # Prune stale entries opportunistically.
            if len(self._counts) > 10000:
                self._counts = {k: v for k, v in self._counts.items() if now - v[0] < 60}
            return count <= limit_per_min

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()


RATE_LIMITER = RateLimiter()
