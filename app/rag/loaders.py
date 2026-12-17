"""Document loaders: PDF, DOCX, TXT, MD, HTML -> (text, metadata) pages/sections.

Each loader returns a list of ``(text, metadata)`` where metadata always
carries ``source`` and, for PDFs, ``page``. Imports are lazy so a missing
optional parser fails only for that file type, with a clear error.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from pathlib import Path


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


def _html_to_text(raw: str) -> str:
    p = _TextExtractor()
    p.feed(raw)
    return html.unescape("\n".join(p.parts))


def load_document(filename: str, content: bytes) -> list[tuple[str, dict]]:
    """Load one uploaded file. ``filename`` decides the parser."""
    ext = Path(filename).suffix.lower()
    source = Path(filename).name
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:
            raise ValueError("pypdf is not installed; install it to ingest PDFs.") from e
        import io

        reader = PdfReader(io.BytesIO(content))
        out = []
        for i, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                out.append((text, {"source": source, "page": i}))
        return out
    if ext == ".docx":
        try:
            import docx
        except ImportError as e:
            raise ValueError("python-docx is not installed.") from e
        import io

        doc = docx.Document(io.BytesIO(content))
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        return [(text, {"source": source})] if text.strip() else []
    if ext in (".html", ".htm"):
        text = _html_to_text(content.decode("utf-8", errors="ignore"))
        return [(text, {"source": source})] if text.strip() else []
    if ext in (".txt", ".md"):
        text = content.decode("utf-8-sig", errors="ignore")
        return [(text, {"source": source})] if text.strip() else []
    raise ValueError(f"Unsupported document type: {ext}")


def strip_markdown(text: str) -> str:
    """Light markdown stripping for embedding (keeps the readable text)."""
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*_`]+", "", text)
    return text
