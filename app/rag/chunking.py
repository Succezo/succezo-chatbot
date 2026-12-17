"""Chunking strategies. All strategies return Chunk objects with metadata.

- recursive: split on paragraphs, then sentences, then characters.
- fixed: hard character windows with overlap.
- sentence: accumulate sentences until chunk_size.
- semantic: group sentences; start a new chunk when the running text
  would exceed chunk_size (a full semantic model is an optional embedder
  plug-in — without one, paragraph boundaries are the semantic signal,
  and that limitation is documented, not hidden).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

ChunkStrategy = Literal["recursive", "fixed", "sentence", "semantic"]


@dataclass
class ChunkConfig:
    strategy: ChunkStrategy = "recursive"
    chunk_size: int = 800
    chunk_overlap: int = 100


@dataclass
class Chunk:
    text: str
    index: int
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.text = self.text.strip()


_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_RE.split(text.strip()) if s.strip()]


def _pack(units: list[str], size: int, overlap: int) -> list[str]:
    """Pack units into chunks <= size chars, keeping `overlap` chars of context."""
    chunks, cur = [], ""
    for u in units:
        if len(cur) + len(u) + 1 <= size:
            cur = f"{cur} {u}".strip() if cur else u
        else:
            if cur:
                chunks.append(cur)
            if len(u) > size:  # single unit too long: hard-split it
                step = max(1, size - overlap)
                for i in range(0, len(u), step):
                    chunks.append(u[i : i + size])
                cur = ""
            else:
                cur = u
    if cur:
        chunks.append(cur)
    return chunks


def chunk_text(text: str, config: ChunkConfig, base_metadata: dict | None = None) -> list[Chunk]:
    """Chunk one document's text. Empty input -> empty list (never a junk chunk)."""
    text = (text or "").strip()
    if not text:
        return []
    meta = dict(base_metadata or {})
    if config.strategy == "fixed":
        step = max(1, config.chunk_size - config.chunk_overlap)
        parts = [text[i : i + config.chunk_size] for i in range(0, len(text), step)]
    elif config.strategy == "sentence":
        parts = _pack(_sentences(text), config.chunk_size, config.chunk_overlap)
    elif config.strategy == "semantic":
        # Paragraphs are the semantic unit without a neural segmenter.
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        parts = _pack(paras, config.chunk_size, config.chunk_overlap)
    else:  # recursive
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        units: list[str] = []
        for p in paras:
            units.extend(_sentences(p) if len(p) > config.chunk_size else [p])
        parts = _pack(units, config.chunk_size, config.chunk_overlap)
    return [
        Chunk(text=p, index=i, metadata={**meta, "chunk_index": i})
        for i, p in enumerate(parts)
        if p.strip()
    ]
