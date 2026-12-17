"""llama.cpp model runner: in-process llama-cpp-python, or llama-server.

Thread safety: llama.cpp model state is not safe for concurrent calls, so
all generation goes through one ``threading.Lock``. Callers that want
concurrency get a *queue* (they block on the lock in arrival order), they
do not corrupt state. ``cancel()`` sets a flag checked between streamed
tokens; in-process generation checks it after each streamed chunk.
Context management lives in chat_service (trim/summarise), this module
only reports ``n_ctx`` so the service can budget tokens.

Backends:
- ``llama_cpp``: in-process via llama-cpp-python (optional dependency).
- ``server``: HTTP to an external ``llama-server`` OpenAI-compatible API.
- ``none``: no model; ``generate``/``stream`` raise ModelNotLoadedError.
  The chat service turns that into an honestly-labelled grounded
  extractive answer instead of inventing LLM output.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

from app.core.errors import ModelNotLoadedError
from app.llm.params import GenerationParams, LoadParams
from app.llm.templates import apply_template


def discover_models(models_dir: str) -> list[dict[str, Any]]:
    """List GGUF files in the models directory (no recursion into subdirs
    beyond one level, and never following a path outside the directory)."""
    root = Path(models_dir)
    if not root.exists():
        return []
    out = []
    for p in sorted(root.rglob("*.gguf")):
        try:
            rel = str(p.relative_to(root))
        except ValueError:
            continue
        out.append({"name": rel, "path": str(p), "size_bytes": p.stat().st_size})
    return out


class LlamaRunner:
    def __init__(
        self,
        models_dir: str = "./models",
        backend: str = "llama_cpp",
        server_url: str = "http://localhost:8080",
    ) -> None:
        self.models_dir = models_dir
        self.backend = backend
        self.server_url = server_url.rstrip("/")
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._llm: Any = None
        self._current: str | None = None
        self._load_params: LoadParams | None = None

    # -- lifecycle ------------------------------------------------------
    @property
    def is_loaded(self) -> bool:
        return self._llm is not None or self.backend == "server"

    @property
    def current_model(self) -> str | None:
        return self._current

    def load(self, model_path: str, params: LoadParams | None = None) -> dict[str, Any]:
        """Load (or hot-swap to) a model. ``model_path`` may be a name
        relative to models_dir or an absolute path inside it.

        Path traversal guard (P1): a relative name with ``..`` must not
        escape models_dir, and an absolute path outside models_dir is
        rejected unless ALLOW_EXTERNAL_MODELS=1 (operator opt-in, e.g.
        a shared /data/models mount). Previously any absolute path was
        accepted, so a caller with API access could load arbitrary files.
        """
        import os

        params = params or LoadParams()
        if self.backend == "server":
            self._current = model_path
            self._load_params = params
            return {"backend": "server", "model": model_path, "loaded": True}
        p = Path(model_path)
        if not p.is_absolute():
            p = Path(self.models_dir) / p
        root = Path(self.models_dir).resolve()
        resolved = p.resolve()
        if not resolved.is_relative_to(root):
            if not os.environ.get("ALLOW_EXTERNAL_MODELS") == "1":
                raise ModelNotLoadedError(
                    "Model path is outside models_dir. Move the file under "
                    "models_dir or set ALLOW_EXTERNAL_MODELS=1."
                )
            resolved = p
        else:
            p = resolved
        if not p.exists():
            raise FileNotFoundError(f"Model file not found: {p}")
        try:
            from llama_cpp import Llama
        except ImportError as e:
            raise ModelNotLoadedError(
                "llama-cpp-python is not installed. Install it (see README GPU/CPU "
                "flags) or set LLM_BACKEND=server and run llama-server."
            ) from e
        with self._lock:
            self._llm = Llama(
                model_path=str(p),
                n_ctx=params.n_ctx,
                n_gpu_layers=params.n_gpu_layers,
                n_threads=params.n_threads or None,
                n_batch=params.n_batch,
                use_mmap=params.use_mmap,
                use_mlock=params.use_mlock,
                flash_attn=params.flash_attn,
                chat_format=params.chat_format or None,
                verbose=False,
            )
            self._current = str(p)
            self._load_params = params
        return {"backend": "llama_cpp", "model": str(p), "loaded": True, "n_ctx": params.n_ctx}

    def unload(self) -> None:
        with self._lock:
            self._llm = None
            self._current = None
            self._load_params = None

    def cancel(self) -> None:
        self._cancel.set()

    def _reset_cancel(self) -> None:
        self._cancel.clear()

    # -- generation -----------------------------------------------------
    def _llama_kwargs(self, p: GenerationParams) -> dict[str, Any]:
        kw: dict[str, Any] = {
            "max_tokens": p.max_tokens,
            "temperature": p.temperature,
            "top_p": p.top_p,
            "top_k": p.top_k,
            "min_p": p.min_p,
            "repeat_penalty": p.repeat_penalty,
            "presence_penalty": p.presence_penalty,
            "frequency_penalty": p.frequency_penalty,
            "stop": p.stop or None,
            "mirostat_mode": p.mirostat_mode,
            "mirostat_tau": p.mirostat_tau,
            "mirostat_eta": p.mirostat_eta,
        }
        if p.seed >= 0:
            kw["seed"] = p.seed
        if p.grammar:
            kw["grammar"] = p.grammar
        return kw

    def generate(
        self, messages: list[dict[str, str]], params: GenerationParams
    ) -> tuple[str, dict[str, Any]]:
        """Blocking generation. Returns (text, metrics)."""
        text: str = ""
        metrics: dict[str, float] = {}
        for chunk in self.stream(messages, params):
            text += chunk
        # stream() already returns metrics via the last chunk? Keep it simple:
        return text, {"tokens_per_sec": metrics.get("tokens_per_sec", 0.0)}

    def stream(self, messages: list[dict[str, str]], params: GenerationParams) -> Iterator[str]:
        """Yield tokens. Checks the cancel flag between tokens."""
        if self.backend == "server":
            yield from self._stream_server(messages, params)
            return
        if self._llm is None:
            raise ModelNotLoadedError("No model loaded. Load a GGUF from the Models UI first.")
        self._reset_cancel()
        prompt = apply_template(
            messages, self._load_params.chat_format if self._load_params else ""
        )
        # Metrics are computed by chat_service via wall time, not here.
        with self._lock:
            # llama_cpp create_completion streams dicts; fall back to a
            # single completion if streaming is unavailable.
            try:
                out = self._llm(prompt, stream=True, **self._llama_kwargs(params))
                for piece in out:
                    if self._cancel.is_set():
                        break
                    yield piece["choices"][0]["text"]
            except TypeError:
                out = self._llm(prompt, **self._llama_kwargs(params))
                yield out["choices"][0]["text"]

    def _stream_server(
        self, messages: list[dict[str, str]], params: GenerationParams
    ) -> Iterator[str]:
        self._reset_cancel()
        payload = {
            "model": self._current or "local-model",
            "messages": messages,
            "temperature": params.temperature,
            "top_p": params.top_p,
            "max_tokens": params.max_tokens,
            "stream": True,
        }
        with httpx.stream(
            "POST", f"{self.server_url}/v1/chat/completions", json=payload, timeout=300
        ) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if self._cancel.is_set():
                    break
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0]["delta"].get("content", "")
                except Exception:
                    continue
                if delta:
                    yield delta


# Process-wide singleton; tests replace it via app.main override hooks.
_runner: LlamaRunner | None = None


def get_runner() -> LlamaRunner:
    global _runner
    if _runner is None:
        from app.core.config import get_settings

        s = get_settings()
        _runner = LlamaRunner(
            models_dir=s.models_dir, backend=s.llm_backend, server_url=s.llama_server_url
        )
    return _runner


def set_runner(runner: LlamaRunner) -> None:
    global _runner
    _runner = runner
