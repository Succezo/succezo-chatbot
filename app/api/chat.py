"""Chat routes: POST /chat, POST /chat/stream (SSE), POST /chat/cancel."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.api.schemas import ChatRequest, ChatResponse
from app.core.security import require_api_key
from app.db import repo
from app.llm.runner import get_runner
from app.services.chat_service import ChatService, effective_config
from app.services.identity_service import resolve_payload_identity


def _new_session_id(db, payload: ChatRequest) -> str:
    """Create a session for a chat without one, honouring identity
    capture and the identity_required setting (see sessions.py)."""
    try:
        identity_id = resolve_payload_identity(db, payload)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    if bool(repo.get_all_settings(db).get("identity_required", False)) and not identity_id:
        raise HTTPException(
            status_code=422,
            detail="Identity capture is required (identity_required is on)",
        )
    return repo.create_session(db, identity_id=identity_id).id


router = APIRouter(tags=["chat"], dependencies=[Depends(require_api_key)])


def _service_and_cfg(payload: ChatRequest):
    db = repo.get_session()
    cfg = effective_config(db, payload.overrides)
    if payload.mode:
        cfg["mode"] = payload.mode
    # Router normalisation: UI sends retrieval.top_k as retrieval_top_k.
    if "retrieval" in payload.overrides and isinstance(payload.overrides["retrieval"], dict):
        cfg["retrieval_top_k"] = payload.overrides["retrieval"].get(
            "top_k", cfg.get("retrieval_top_k", 5)
        )
    return db, cfg


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest):
    db, cfg = _service_and_cfg(payload)
    try:
        svc = ChatService(db)
        sid = payload.session_id
        if not sid or not repo.get_session_row(db, sid):
            sid = _new_session_id(db, payload)
        result = svc.chat(sid, payload.message, payload.collections, cfg)
        return ChatResponse(**result)
    finally:
        db.close()


@router.post("/chat/stream")
def chat_stream(payload: ChatRequest):
    db, cfg = _service_and_cfg(payload)
    svc = ChatService(db)
    # v1.7 audit P3: if _new_session_id raised here, the DB session
    # was never closed (the non-stream path closes in finally).
    try:
        sid = payload.session_id
        if not sid or not repo.get_session_row(db, sid):
            sid = _new_session_id(db, payload)
    except Exception:
        db.close()
        raise

    def gen():
        try:
            yield from svc.stream(sid, payload.message, payload.collections, cfg)
        finally:
            db.close()

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.post("/chat/cancel")
def cancel() -> dict:
    get_runner().cancel()
    return {"cancelled": True}
