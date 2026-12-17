"""Fetch a web page for knowledge-base ingestion, with SSRF protection.

Why this module exists separately: a URL supplied by a user is
untrusted input that the server will fetch. Fetching it naively would
let an attacker make the server read internal services (cloud metadata
at 169.254.169.254, localhost admin panels, intranet hosts) and return
their contents into the index. So every URL — including every redirect
target — is validated before it is fetched:

- only http/https, no credentials embedded in the URL;
- a literal IP must be globally routable, otherwise it is rejected;
- a hostname is resolved with DNS and *every* resolved address must be
  globally routable, otherwise it is rejected, and redirects are
  re-checked the same way. Residual risk, stated honestly (v1.7
  audit P1): httpx re-resolves the hostname at fetch time, so a
  DNS-rebinding (TOCTOU) attack — public IP at validation, private
  IP at fetch — is still possible in principle. It requires an
  API-key holder ingesting a domain whose DNS the attacker controls
  with a low TTL, so for this single-instance operator tool the
  practical risk is low, but the earlier docstring claim that the
  hole was closed was false and is corrected here;
- at most 5 redirects, each re-validated;
- at most 5 MB of body, enforced while streaming (v1.7 audit P2:
  previously httpx.get buffered the whole body before the cap was
  checked; now the fetch streams and aborts over the cap), so a huge
  response is never fully buffered;
- only HTML, plain text, Markdown, PDF and DOCX are accepted; anything
  else is rejected rather than indexed as garbage.

Private/intranet URLs can be enabled deliberately by the operator with
``URL_INGEST_ALLOW_PRIVATE=1`` in the environment (a security boundary,
so it is an env flag, not a UI toggle). The default is off.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

MAX_REDIRECTS = 5
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_SEC = 30.0

# content-type prefix -> synthetic extension for load_document()
_CONTENT_TYPES: dict[str, str] = {
    "text/html": ".html",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}


class UrlIngestError(ValueError):
    """User-facing URL fetch failure (message is safe to return)."""


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    # is_global is False for private, loopback, link-local, multicast,
    # reserved, unspecified and CGNAT ranges — exactly what we block.
    return ip.is_global


def validate_url(url: str, allow_private: bool = False) -> str:
    """Validate one URL and return its normalised form.

    Raises UrlIngestError on any problem. DNS is resolved here so a
    hostname pointing at a private address is caught before fetching.
    """
    if not url or not url.strip():
        raise UrlIngestError("URL is required")
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise UrlIngestError("Only http:// and https:// URLs can be ingested")
    if parsed.username or parsed.password:
        raise UrlIngestError("URLs with embedded credentials are not allowed")
    host = parsed.hostname
    if not host:
        raise UrlIngestError("URL has no host")
    if allow_private:
        return parsed.geturl()
    # Literal IP: check directly, no DNS needed.
    try:
        ipaddress.ip_address(host)
        is_literal = True
    except ValueError:
        is_literal = False
    if is_literal:
        if not _is_public_ip(host):
            raise UrlIngestError(f"Refusing to fetch non-public address: {host}")
        return parsed.geturl()
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise UrlIngestError(f"Could not resolve host {host}: {e}") from e
    addresses = {str(info[4][0]) for info in infos}
    if not addresses:
        raise UrlIngestError(f"Could not resolve host {host}")
    for addr in addresses:
        if not _is_public_ip(addr):
            raise UrlIngestError(f"Host {host} resolves to non-public address {addr}")
    return parsed.geturl()


class _StreamedResponse:
    """httpx streaming response wrapper. Holds the client open for
    the duration of the stream (a bare client.send response would
    lose its connection pool if the client went out of scope) and
    exposes the status/headers/iter_bytes surface fetch_url uses,
    so test doubles with the same surface keep working."""

    def __init__(self, client, response):
        self._client = client
        self._response = response
        self.status_code = response.status_code
        self.headers = response.headers

    def iter_bytes(self, chunk_size: int = 8192):
        yield from self._response.iter_bytes(chunk_size)

    @property
    def content(self) -> bytes:
        return self._response.read()

    def close(self) -> None:
        try:
            self._response.close()
        finally:
            self._client.close()


def _get(url: str):
    """One HTTP GET without following redirects (tests monkeypatch this).

    Private destinations (localhost, IP literals that are not global)
    are fetched with trust_env=False: they must never go through an
    egress proxy, which could resolve or reach something different
    from what validate_url checked. Public URLs keep the default proxy
    environment handling, so corporate proxies still work.

    Streams (v1.7 audit P2): the response body is NOT buffered here;
    fetch_url reads it in chunks and aborts over MAX_BYTES.
    """
    import httpx

    host = urlparse(url).hostname or ""
    trust_env = True
    if host == "localhost":
        trust_env = False
    else:
        try:
            if not ipaddress.ip_address(host).is_global:
                trust_env = False
        except ValueError:
            pass
    client = httpx.Client(
        trust_env=trust_env,
        timeout=TIMEOUT_SEC,
        headers={"User-Agent": "LlamaRAGChatbot/1.4.0 (+local knowledge-base ingestion)"},
    )
    req = client.build_request("GET", url)
    return _StreamedResponse(client, client.send(req, stream=True, follow_redirects=False))


def _extension_for(content_type: str, url: str) -> str:
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype in _CONTENT_TYPES:
        return _CONTENT_TYPES[ctype]
    # Fall back to the URL's own suffix for extensionless HTML serves.
    path = urlparse(url).path.lower()
    for ext in (".html", ".htm", ".pdf", ".docx", ".txt", ".md"):
        if path.endswith(ext):
            return ext
    raise UrlIngestError(f"Unsupported content type for ingestion: {ctype or 'unknown'}")


def fetch_url(
    url: str, allow_private: bool = False, max_bytes: int = MAX_BYTES
) -> tuple[str, bytes, str]:
    """Fetch a URL for ingestion.

    Returns ``(final_url, content, extension)`` where extension is the
    synthetic file extension load_document() should parse with.
    Raises UrlIngestError on any validation, network, status, size or
    type failure — never returns partial or unvalidated content.
    """
    current = validate_url(url, allow_private=allow_private)
    for _ in range(MAX_REDIRECTS + 1):
        try:
            resp = _get(current)
        except Exception as e:  # noqa: BLE001 - network errors are user-facing
            raise UrlIngestError(f"Could not fetch {current}: {e}") from e
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("location") if hasattr(resp, "headers") else None
            if hasattr(resp, "close"):
                resp.close()
            if not location:
                raise UrlIngestError(f"Redirect from {current} has no Location header")
            current = validate_url(urljoin(current, location), allow_private=allow_private)
            continue
        if resp.status_code != 200:
            if hasattr(resp, "close"):
                resp.close()
            raise UrlIngestError(f"URL returned HTTP {resp.status_code}: {current}")
        body = b""
        try:
            # Stream when the response supports it; fall back to .content
            # for simple test doubles that only expose content.
            stream = getattr(resp, "iter_bytes", None)
            if callable(stream):
                for chunk in stream():
                    body += chunk
                    if len(body) > max_bytes:
                        raise UrlIngestError(
                            f"URL content exceeds {max_bytes // (1024 * 1024)} MB limit"
                        )
            else:
                body = resp.content
                if len(body) > max_bytes:
                    raise UrlIngestError(
                        f"URL content exceeds {max_bytes // (1024 * 1024)} MB limit"
                    )
        finally:
            if hasattr(resp, "close"):
                resp.close()
        headers = getattr(resp, "headers", {}) or {}
        ext = _extension_for(headers.get("content-type", ""), current)
        return current, body, ext
    raise UrlIngestError(f"Too many redirects fetching {url}")
