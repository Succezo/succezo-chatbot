"""Chat service: session + retrieval + prompt + LLM + citations + metrics.

Flow for one user message:
1. Load effective config: YAML defaults < env < DB UI overrides < per-request overrides.
2. Try the analytical engine first (whitelisted aggregates over registered
   DataFrames for the selected collections). The LLM only explains a
   computed result; it never computes it.
3. If mode != chat, retrieve (hybrid RRF + MMR + optional rerank).
4. Strict mode with no evidence -> NOT_FOUND, no LLM call, no invention,
   and (if WhatsApp routing is enabled) a WhatsApp escalation.
5. Otherwise build the prompt and stream tokens from the runner.
   If no model is loaded, return an extractive answer quoted from the
   retrieved chunks, labelled backend=fallback_extract — never presented
   as LLM output.
6. A "no actual response" (strict no-evidence, or no model AND no
   chunks) creates a WhatsApp escalation when routing is enabled
   (see services/whatsapp.py). The escalation is returned with the
   answer so the GUI can show the wa.me link immediately.

v1.1 fix: streaming is now true token streaming. Previously ``stream()``
ran the full chat, recorded messages, then re-streamed the finished
answer word-by-word, so a slow model showed nothing until it finished.
Now ``stream_chat()`` yields runner tokens as they arrive and records
messages only after the stream ends or is cancelled.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.data.query_engine import execute as exec_plan
from app.data.query_engine import parse_question
from app.data.schema_inference import load_dataframe
from app.db import repo
from app.db.models import DataSource
from app.llm.params import GenerationParams
from app.llm.runner import get_runner
from app.rag.embeddings import get_embedder
from app.rag.prompt_builder import NOT_FOUND, build_messages, extractive_answer
from app.rag.retriever import RetrievalParams, RetrievedChunk, Retriever, approx_tokens
from app.rag.vectorstore import get_vectorstore
from app.services.whatsapp import create_escalation, find_mapping


def effective_config(db, overrides: dict | None = None) -> dict:
    """Merge YAML defaults, DB UI overrides, and per-request overrides."""
    from app.core.config import get_settings

    s = get_settings()
    yaml_cfg = s.yaml_config or {}
    cfg: dict[str, Any] = {}
    for section in (
        "model",
        "generation",
        "retrieval",
        "chunking",
        "embedding",
        "chat",
        "ui",
        "whatsapp",
    ):
        values = yaml_cfg.get(section, {}) or {}
        if section == "retrieval":
            for k, v in values.items():
                cfg["mode" if k == "mode" else f"retrieval_{k}"] = v
        elif section == "embedding":
            cfg["embedding_kind"] = values.get("kind", cfg.get("embedding_kind"))
            cfg["embedding_model"] = values.get("model", cfg.get("embedding_model"))
        elif section == "whatsapp":
            # YAML uses short keys (routing_enabled); code uses
            # whatsapp_routing_enabled — normalise here, not in callers.
            for k, v in values.items():
                cfg[k if k.startswith("whatsapp_") else f"whatsapp_{k}"] = v
        else:
            cfg.update(values)
    cfg.update(repo.get_all_settings(db))
    if overrides:
        cfg.update({k: v for k, v in overrides.items() if v is not None})
    return cfg


class ChatService:
    def __init__(self, db) -> None:
        self.db = db

    def _retriever(self, cfg: dict) -> Retriever:
        from app.core.config import get_settings

        s = get_settings()
        store, _backend = get_vectorstore(s.chroma_dir)
        embedder = get_embedder(
            cfg.get("embedding_kind", s.embedding_kind),
            cfg.get("embedding_model", s.embedding_model),
        )
        return Retriever(store, embedder)

    def history(self, session_id: str) -> list[dict[str, str]]:
        sess = repo.get_session_row(self.db, session_id)
        if not sess:
            return []
        return [{"role": m.role, "content": m.content} for m in sess.messages]

    def _normalise_mode(self, cfg: dict) -> str:
        mode = cfg.get("mode", cfg.get("retrieval_mode", "rag"))
        return {"hybrid": "rag", "kb_only": "rag_strict", "kb_first": "rag"}.get(mode, mode)

    def _analytical(self, question: str, collections: list[str]) -> dict | None:
        """Whitelisted aggregate over registered DataFrames, or None.
        DataSource paths are confined to the uploads directory: a
        crafted row must not make the service read arbitrary files."""
        from app.core.config import get_settings

        uploads = Path(get_settings().data_dir, "uploads").resolve()
        sources = self.db.query(DataSource).all()
        for src in sources:
            if collections and src.collection not in collections:
                continue
            try:
                p = Path(src.file_path).resolve()
                if not p.is_relative_to(uploads):
                    continue
                raw = p.read_bytes()
                df, _info = load_dataframe(src.filename, raw)
            except Exception:
                continue
            plan = parse_question(question, df)
            if plan is None:
                continue
            result = exec_plan(plan, df)
            return {"source": src.filename, "plan": plan, "result": result}
        return None

    def _prepare(self, session_id: str, question: str, collections: list[str], cfg: dict) -> dict:
        mode = self._normalise_mode(cfg)
        gen = GenerationParams(
            temperature=float(cfg.get("temperature", 0.7)),
            top_p=float(cfg.get("top_p", 0.9)),
            top_k=int(cfg.get("top_k", 40)),
            max_tokens=int(cfg.get("max_tokens", 512)),
            repeat_penalty=float(cfg.get("repeat_penalty", 1.1)),
            stop=list(cfg.get("stop", []) or []),
        )
        hist = self.history(session_id)
        chunks: list[RetrievedChunk] = []
        debug: dict = {"retrieval": {}}
        if mode != "chat":
            retriever = self._retriever(cfg)
            ret_top_k = cfg.get("retrieval_top_k", cfg.get("top_k_retrieval", 5))
            rparams = RetrievalParams(
                top_k=int(ret_top_k),
                similarity_threshold=float(
                    cfg.get("retrieval_similarity_threshold", cfg.get("similarity_threshold", 0.0))
                ),
                hybrid_weight=float(
                    cfg.get("retrieval_hybrid_weight", cfg.get("hybrid_weight", 0.5))
                ),
                mmr_lambda=float(cfg.get("retrieval_mmr_lambda", cfg.get("mmr_lambda", 0.7))),
                use_mmr=bool(cfg.get("retrieval_use_mmr", cfg.get("use_mmr", True))),
                rerank=bool(cfg.get("retrieval_rerank", cfg.get("rerank", False))),
                token_budget=int(cfg.get("retrieval_token_budget", cfg.get("token_budget", 3000))),
            )
            chunks, debug = retriever.retrieve(
                question,
                collections or ["default"],
                rparams,
                history=[] if mode == "rag_strict" else hist,
            )
            debug = {"retrieval": debug}
        system = str(cfg.get("system_prompt", "You are a helpful assistant."))
        n_ctx = int(cfg.get("n_ctx", 4096))
        messages = build_messages(system, question, chunks, hist, mode, n_ctx, gen.max_tokens)
        return {
            "mode": mode,
            "gen": gen,
            "hist": hist,
            "chunks": chunks,
            "debug": debug,
            "messages": messages,
        }

    def _maybe_escalate(
        self,
        session_id: str,
        question: str,
        reason: str,
        collections: list[str],
        cfg: dict,
        force: bool = False,
    ) -> dict | None:
        """Create a WhatsApp escalation for a no-answer, if routing is on
        and (the reason is a no-answer reason, or an explicit mapping
        exists for this reason). Returns the escalation dict or None."""
        if not cfg.get("whatsapp_routing_enabled", False):
            return None
        if not force and reason not in ("no_evidence", "llm_unavailable"):
            if find_mapping(self.db, reason, collections[0] if collections else "*") is None:
                return None
        return create_escalation(self.db, session_id, question, reason, collections, cfg)

    def chat(self, session_id: str, question: str, collections: list[str], cfg: dict) -> dict:
        """Non-streaming chat. Returns answer + citations + metrics + debug
        (+ whatsapp_escalation when a no-answer was routed)."""
        tokens: list[str] = []
        result: dict | None = None
        for kind, payload in self.stream_chat(session_id, question, collections, cfg):
            if kind == "token":
                tokens.append(payload)
            else:
                result = payload
        if result is None:  # pragma: no cover - defensive
            result = {
                "answer": "".join(tokens),
                "citations": [],
                "backend": "unknown",
                "mode": "rag",
                "debug": {},
                "session_id": session_id,
                "metrics": {},
            }
        return result

    def stream_chat(
        self, session_id: str, question: str, collections: list[str], cfg: dict
    ) -> Iterator[tuple[str, Any]]:
        """Yield ('token', text) as tokens arrive, then ('done', result).
        Messages are recorded only after the stream finishes, so a
        cancelled generation does not leave a half-recorded assistant turn
        without its tokens (the partial text is recorded as-is)."""
        mode = self._normalise_mode(cfg)
        # Analytical path: computed, not generated.
        if mode != "chat":
            analytical = self._analytical(question, collections or ["default"])
            if analytical is not None:
                text = (
                    f"Computed from {analytical['source']}: "
                    f"{analytical['plan'].operation} = {analytical['result'].get('result')}"
                    + (
                        f" (grouped by {analytical['plan'].group_by})"
                        if analytical["plan"].group_by
                        else ""
                    )
                )
                citations = [
                    {"source": analytical["source"], "text": text, "score": 1.0, "metadata": {}}
                ]
                result = self._record(
                    session_id,
                    question,
                    text,
                    [],
                    "analytical",
                    mode,
                    {"analytical": str(analytical["plan"])},
                    0.0,
                    citations_override=citations,
                )
                yield ("token", text)
                yield ("done", result)
                return
        prep = self._prepare(session_id, question, collections, cfg)
        chunks, debug, mode = prep["chunks"], prep["debug"], prep["mode"]
        if mode == "rag_strict" and not chunks:
            escalation = self._maybe_escalate(
                session_id, question, "no_evidence", collections or ["default"], cfg, force=True
            )
            result = self._record(
                session_id,
                question,
                NOT_FOUND,
                chunks,
                "rag_strict_no_evidence",
                mode,
                debug,
                0.0,
                escalation=escalation,
            )
            yield ("token", NOT_FOUND)
            yield ("done", result)
            return
        runner = get_runner()
        start = time.time()
        text_parts: list[str] = []
        backend = "fallback_extract"
        try:
            for tok in runner.stream(prep["messages"], prep["gen"]):
                text_parts.append(tok)
                yield ("token", tok)
            backend = runner.backend if runner.current_model else "llama_cpp"
            if runner.current_model:
                backend = f"{runner.backend}:{runner.current_model}"
        except Exception:
            # Real runner failure or no model: honest extractive fallback.
            fallback = (
                extractive_answer(chunks)
                if chunks
                else (
                    "No model is loaded. Load a GGUF model from the Models page, "
                    "or upload knowledge-base content for grounded extractive answers."
                )
            )
            if text_parts:  # partial LLM output exists: keep it, don't overwrite
                text_parts.append(f"\n\n[Generation interrupted; partial answer above. {fallback}]")
            else:
                text_parts = [fallback]
            backend = "fallback_extract"
        text = "".join(text_parts)
        elapsed = max(time.time() - start, 0.001)
        tokens = approx_tokens(text)
        metrics = {
            "latency_sec": round(elapsed, 2),
            "tokens_per_sec": round(tokens / elapsed, 1) if backend != "fallback_extract" else 0.0,
            "approx_tokens": tokens,
        }
        escalation = None
        if backend == "fallback_extract" and not chunks:
            escalation = self._maybe_escalate(
                session_id, question, "llm_unavailable", collections or ["default"], cfg, force=True
            )
        elif backend == "fallback_extract":
            escalation = self._maybe_escalate(
                session_id,
                question,
                "fallback_extract",
                collections or ["default"],
                cfg,
                force=False,
            )
        result = self._record(
            session_id,
            question,
            text,
            chunks,
            backend,
            mode,
            debug,
            elapsed,
            metrics=metrics,
            escalation=escalation,
        )
        yield ("done", result)

    def stream(
        self, session_id: str, question: str, collections: list[str], cfg: dict
    ) -> Iterator[str]:
        """SSE wrapper around stream_chat (kept for the API route)."""
        for kind, payload in self.stream_chat(session_id, question, collections, cfg):
            if kind == "token":
                yield f"data: {json.dumps({'token': payload})}\n\n"
            else:
                yield f"data: {json.dumps({'done': True, 'result': payload})}\n\n"

    def _record(
        self,
        session_id,
        question,
        answer,
        chunks,
        backend,
        mode,
        debug,
        elapsed,
        metrics: dict | None = None,
        escalation: dict | None = None,
        citations_override: list | None = None,
    ):
        citations = citations_override or [
            {"source": c.source, "text": c.text[:600], "score": c.score, "metadata": c.metadata}
            for c in chunks
        ]
        meta: dict[str, Any] = {"backend": backend, "mode": mode, "debug": debug}
        if escalation:
            meta["whatsapp_escalation_id"] = escalation["id"]
        # One atomic commit for the whole turn (see repo.add_conversation_turn).
        repo.add_conversation_turn(
            self.db, session_id, question, answer, citations=citations, meta=meta
        )
        result: dict[str, Any] = {
            "answer": answer,
            "citations": citations,
            "backend": backend,
            "mode": mode,
            "debug": debug,
            "session_id": session_id,
            "metrics": metrics or {},
            "whatsapp_escalation": escalation,
        }
        return result
