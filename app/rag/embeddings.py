"""Pluggable embeddings behind one interface.

``Embedder`` protocol: ``embed(texts) -> list[list[float]]`` and ``dim``.
Implementations:
- ``HashEmbedder`` (default, zero dependencies): deterministic token-hash
  vectors, L2-normalised. Good for tests and offline smoke runs; it is
  *not* a semantic model and the UI reports it as such.
- ``SentenceTransformerEmbedder``: BAAI/bge-small-en-v1.5 by default,
  loaded lazily so importing this module never downloads a model.
- ``LlamaCppEmbedder``: GGUF embedding model via llama-cpp-python.
Embeddings are cached per (model, text) in-process to avoid re-encoding
the same chunk on re-index.
"""

from __future__ import annotations

import hashlib
import math
from typing import Protocol

from app.core.errors import AppError

_cache: dict[tuple[str, str], list[float]] = {}


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    """Deterministic fallback embedder (dim=384)."""

    dim = 384

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        import re as _re

        for text in texts:
            key = ("hash", text)
            if key in _cache:
                out.append(_cache[key])
                continue
            vec = [0.0] * self.dim
            # Regex tokens + plural stemming, matching retriever._tokens,
            # so 'refund' and 'refunds' hash to the same bucket.
            for tok in _re.findall(r"[a-z0-9]+", text.lower()):
                if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
                    tok = tok[:-1]
                h = int(hashlib.md5(tok.encode()).hexdigest()[:8], 16)
                vec[h % self.dim] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vec = [v / norm for v in vec]
            # Bounded cache (P2): v1.1 grew _cache without limit, so a
            # large KB could grow process memory indefinitely.
            if len(_cache) >= 10000:
                _cache.clear()
            _cache[key] = vec
            out.append(vec)
        return out


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        self.model_name = model_name
        self._model = None
        self.dim = 384  # bge-small-en-v1.5; updated on first load

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
            self.dim = int(self._model.get_sentence_embedding_dimension())
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [list(map(float, v)) for v in vecs]


class LlamaCppEmbedder:
    def __init__(self, llama: object) -> None:
        self._llama = llama
        self.dim = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            emb = self._llama.embed(text)  # type: ignore[attr-defined]
            if self.dim == 0:
                self.dim = len(emb)
            out.append([float(v) for v in emb])
        return out


def get_embedder(kind: str, model_name: str = "BAAI/bge-small-en-v1.5") -> Embedder:
    """Factory. ``sentence_transformers``/``llama_cpp`` kinds raise a clear
    error when the optional dependency is missing, instead of silently
    substituting a different embedding space (which would corrupt recall)."""
    if kind == "sentence_transformers":
        try:
            import sentence_transformers  # noqa: F401
        except ImportError as e:
            raise AppError(
                "sentence-transformers is not installed. "
                "Install the [full] extras, or use kind=hash."
            ) from e
        return SentenceTransformerEmbedder(model_name)
    if kind == "llama_cpp":
        raise AppError(
            "LlamaCppEmbedder requires a loaded llama.cpp embedding model; "
            "wire it via runner in chat_service (see README)."
        )
    return HashEmbedder()
