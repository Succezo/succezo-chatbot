"""URL ingestion: SSRF validation, fetch handling, end-to-end indexing.

Network is never touched: DNS and HTTP are monkeypatched, except the
private-address cases, which are rejected from the address itself
(localhost resolves locally, so that case needs no external DNS).
"""

import os
import socket
import time

import pytest

from app.rag import url_ingest
from app.rag.url_ingest import UrlIngestError, fetch_url, validate_url


def _public_dns(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, None, None, None, ("93.184.216.34", 0))],
    )


class _FakeResp:
    def __init__(self, status=200, ctype="text/html", body=b"", location=None):
        self.status_code = status
        self.headers = {"content-type": ctype}
        if location:
            self.headers["location"] = location
        self._body = body

    def iter_bytes(self):
        yield self._body


def test_validate_blocks_private_and_schemes():
    for bad in (
        "http://127.0.0.1/admin",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://172.16.0.9/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://localhost:8000/secret",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://user:pass@example.com/",
        "",
    ):
        with pytest.raises(UrlIngestError):
            validate_url(bad)


def test_validate_allows_public_host(monkeypatch):
    _public_dns(monkeypatch)
    assert validate_url("https://example.com/page") == "https://example.com/page"


def test_validate_blocks_host_resolving_private(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, None, None, None, ("10.1.2.3", 0))],
    )
    with pytest.raises(UrlIngestError):
        validate_url("https://evil.example.com/")


def test_fetch_html_and_type(monkeypatch):
    _public_dns(monkeypatch)
    html = b"<html><body><p>The quokka is a small marsupial.</p></body></html>"
    monkeypatch.setattr(url_ingest, "_get", lambda url: _FakeResp(200, "text/html", html))
    final, content, ext = fetch_url("https://example.com/quokka")
    assert final == "https://example.com/quokka"
    assert ext == ".html"
    assert content == html
    # Unsupported type is rejected, not indexed as garbage.
    monkeypatch.setattr(url_ingest, "_get", lambda url: _FakeResp(200, "application/json", b"{}"))
    with pytest.raises(UrlIngestError):
        fetch_url("https://example.com/data.json")


def test_fetch_redirect_to_private_is_refused(monkeypatch):
    _public_dns(monkeypatch)
    calls = []

    def fake_get(url):
        calls.append(url)
        return _FakeResp(302, location="http://127.0.0.1/admin")

    monkeypatch.setattr(url_ingest, "_get", fake_get)
    with pytest.raises(UrlIngestError):
        fetch_url("https://example.com/start")
    assert len(calls) == 1, "redirect target must be validated before it is fetched"


def test_fetch_size_cap(monkeypatch):
    _public_dns(monkeypatch)
    monkeypatch.setattr(url_ingest, "_get", lambda url: _FakeResp(200, "text/plain", b"x" * 1000))
    with pytest.raises(UrlIngestError):
        fetch_url("https://example.com/big", max_bytes=100)


def test_url_ingest_end_to_end(client, monkeypatch):
    _public_dns(monkeypatch)
    html = (
        b"<html><body><h1>Quokka guide</h1>"
        b"<p>The quokka is a small marsupial from Western Australia.</p></body></html>"
    )
    monkeypatch.setattr(url_ingest, "_get", lambda url: _FakeResp(200, "text/html", html))
    r = client.post(
        "/api/v1/ingest/url",
        json={"url": "https://example.com/quokka-guide", "collection": "default"},
    )
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    for _ in range(50):
        job = client.get(f"/api/v1/ingest/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "done", job
    assert job["detail"]["chunks"] >= 1
    # Retrieval cites the URL, not a synthetic filename.
    chat = client.post(
        "/api/v1/chat",
        json={"message": "What is a quokka?", "collections": ["default"], "mode": "rag"},
    ).json()
    assert any(c["source"] == "https://example.com/quokka-guide" for c in chat["citations"])
    # Same content twice is deduped, not double-indexed.
    r2 = client.post(
        "/api/v1/ingest/url",
        json={"url": "https://example.com/quokka-guide", "collection": "default"},
    )
    job2 = r2.json()["job_id"]
    for _ in range(50):
        job = client.get(f"/api/v1/ingest/jobs/{job2}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["detail"]["deduped"] == ["https://example.com/quokka-guide"]


def test_url_reindex_extensionless_url(client, monkeypatch):
    """v1.4.1 audit: re-indexing an extensionless URL failed because
    re-index parsed by the registry name (no suffix). The saved file
    now carries the fetched extension, and re-index parses by it."""
    _public_dns(monkeypatch)
    html = b"<html><body><p>Reindexable quokka notes.</p></body></html>"
    monkeypatch.setattr(url_ingest, "_get", lambda url: _FakeResp(200, "text/html", html))
    r = client.post(
        "/api/v1/ingest/url",
        json={"url": "https://example.com/guide", "collection": "default"},
    )
    job_id = r.json()["job_id"]
    for _ in range(50):
        job = client.get(f"/api/v1/ingest/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "done", job
    docs = client.get("/api/v1/collections/default/documents").json()["documents"]
    assert len(docs) == 1
    re = client.post(f"/api/v1/collections/default/documents/{docs[0]['id']}/reindex")
    assert re.status_code == 200, re.text
    assert re.json()["chunks"] >= 1


def test_frontend_dotenv_fills_api_key(tmp_path, monkeypatch):
    """api_client must pick up API_KEY from .env when not exported."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))
    import api_client

    env_file = tmp_path / ".env"
    env_file.write_text("API_KEY=dotenv-key-123\nBACKEND_URL=http://localhost:8000\n")
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("BACKEND_URL", raising=False)
    api_client._load_dotenv(env_file)
    assert os.environ["API_KEY"] == "dotenv-key-123"
    # Shell exports win over .env.
    monkeypatch.setenv("API_KEY", "shell-key")
    api_client._load_dotenv(env_file)
    assert os.environ["API_KEY"] == "shell-key"


def test_url_ingest_api_refuses_private(client):
    r = client.post(
        "/api/v1/ingest/url",
        json={"url": "http://127.0.0.1:8000/secret", "collection": "default"},
    )
    assert r.status_code == 400
    assert "non-public" in r.json()["detail"]
