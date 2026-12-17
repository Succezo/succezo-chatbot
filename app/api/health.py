"""Health, metrics, logs.

/health is public by design (liveness only, no data). /metrics and /logs
require the API key when one is configured — v1.1 put all three on one
unauthenticated router, so metrics/logs were public even with API_KEY set.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends

from app import __version__
from app.core.brand import brand_info
from app.core.config import get_settings
from app.core.logging import RING
from app.core.security import require_api_key
from app.llm.runner import discover_models, get_runner
from app.rag.vectorstore import get_vectorstore

router = APIRouter(tags=["health"])
_STARTED = time.time()
_REQUESTS = {"count": 0}


@router.get("/health")
def health() -> dict:
    s = get_settings()
    store, backend = get_vectorstore(s.chroma_dir)
    runner = get_runner()
    return {
        "status": "ok",
        "brand": brand_info(__version__)["brand"],
        "product": brand_info(__version__)["product"],
        "tagline": brand_info(__version__)["tagline"],
        "version": __version__,
        "uptime_sec": round(time.time() - _STARTED, 1),
        "vectorstore": backend,
        "llm_backend": runner.backend,
        "model_loaded": runner.is_loaded,
        "model": runner.current_model,
        "models_available": len(discover_models(s.models_dir)),
        "embedding_kind": s.embedding_kind,
    }


@router.get("/metrics")
def metrics(_: None = Depends(require_api_key)) -> dict:
    return {"requests": _REQUESTS["count"], "uptime_sec": round(time.time() - _STARTED, 1)}


@router.get("/logs")
def logs(_: None = Depends(require_api_key)) -> dict:
    return {"logs": list(RING.buffer)}
