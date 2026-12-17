"""Small HTTP client for the FastAPI backend, shared by all Streamlit pages.

Pages import it with a sys.path insertion (Streamlit runs each page as a
script). No Streamlit code lives here, so it is testable in isolation.
"""

from __future__ import annotations

import base64
import os

import httpx


def _load_dotenv(env_file=None) -> None:
    """Load API_KEY/BACKEND_URL from the project .env when they are not
    already exported. Gap found in the v1.4.1 audit: the backend reads
    .env via pydantic-settings, but this client only read os.environ,
    so with API_KEY set only in .env the backend required a key the
    frontend never sent and every page failed with 401. No new
    dependency: a tiny KEY=VALUE parser, shell exports always win."""
    if os.environ.get("API_KEY") and os.environ.get("BACKEND_URL"):
        return
    from pathlib import Path

    env_file = env_file or Path(__file__).resolve().parent.parent / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("\"'")
        if key in ("API_KEY", "BACKEND_URL") and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

BASE = os.environ.get("BACKEND_URL", "http://localhost:8000")
API = f"{BASE}/api/v1"


def _client() -> httpx.Client:
    headers = {}
    key = os.environ.get("API_KEY", "")
    if key:
        headers["X-API-Key"] = key
    return httpx.Client(base_url=API, headers=headers, timeout=120)


def get(path: str) -> dict:
    with _client() as c:
        r = c.get(path)
        r.raise_for_status()
        return r.json()


def post(path: str, payload: dict | None = None) -> dict:
    with _client() as c:
        r = c.post(path, json=payload or {})
        r.raise_for_status()
        return r.json()


def put(path: str, payload: dict) -> dict:
    with _client() as c:
        r = c.put(path, json=payload)
        r.raise_for_status()
        return r.json()


def delete(path: str) -> dict:
    with _client() as c:
        r = c.delete(path)
        r.raise_for_status()
        return r.json() if r.content else {}


def get_bytes(path: str) -> bytes:
    """Raw bytes for downloads (backup zip)."""
    with _client() as c:
        r = c.get(path)
        r.raise_for_status()
        return r.content


def upload_documents(
    collection: str,
    files: list[tuple[str, bytes]],
    chunk_size: int = 800,
    strategy: str = "recursive",
) -> dict:
    # v1.2 bug: the Knowledge Base strategy picker was never sent, so
    # every upload used the backend default regardless of the UI choice.
    with _client() as c:
        data = {
            "collection": collection,
            "chunk_size": str(chunk_size),
            "strategy": strategy,
        }
        multipart = [("files", (name, content)) for name, content in files]
        r = c.post("/ingest/documents", data=data, files=multipart)
        r.raise_for_status()
        return r.json()


def ingest_data(collection: str, filename: str, content: bytes, **kwargs) -> dict:
    payload = {
        "collection": collection,
        "filename": filename,
        "content_base64": base64.b64encode(content).decode(),
        **kwargs,
    }
    return post("/ingest/data", payload)


def chat_stream(
    session_id: str | None,
    message: str,
    collections: list[str],
    mode: str | None,
    overrides: dict,
    identity_id: str | None = None,
):
    """Yield (token, done_result) pairs from the SSE endpoint."""
    import json as _json

    _payload = {
        "session_id": session_id,
        "message": message,
        "collections": collections,
        "mode": mode,
        "overrides": overrides,
    }
    if identity_id:
        _payload["identity_id"] = identity_id
    with _client() as c:
        with c.stream(
            "POST",
            "/chat/stream",
            json=_payload,
        ) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = _json.loads(line[5:].strip())
                if "token" in data:
                    yield data["token"], None
                elif data.get("done"):
                    yield "", data["result"]
