"""Session routes: list, create, rename, delete, messages, export."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.schemas import SessionCreate, SessionRename
from app.core.security import require_api_key
from app.db import repo, repo_extra
from app.services.identity_service import resolve_payload_identity

router = APIRouter(tags=["sessions"], dependencies=[Depends(require_api_key)])


@router.get("/sessions")
def list_sessions(limit: int = 50, offset: int = 0) -> dict:
    # One count query (repo.list_sessions_with_counts), not N+1, and
    # bounded pagination — v1.1 returned every session with all messages.
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    db = repo.get_session()
    try:
        return {
            "limit": limit,
            "offset": offset,
            "sessions": [
                {"id": s.id, "title": s.title, "updated_at": s.updated_at, "messages": n}
                for s, n in repo.list_sessions_with_counts(db, limit, offset)
            ],
        }
    finally:
        db.close()


@router.post("/sessions")
def create_session(payload: SessionCreate) -> dict:
    db = repo.get_session()
    try:
        try:
            identity_id = resolve_payload_identity(db, payload)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        if _identity_required(db) and not identity_id:
            raise HTTPException(
                status_code=422,
                detail="Identity capture is required (identity_required is on)",
            )
        s = repo.create_session(db, payload.title, identity_id=identity_id)
        return {"id": s.id, "title": s.title, "identity_id": s.identity_id}
    finally:
        db.close()


def _identity_required(db) -> bool:
    return bool(repo.get_all_settings(db).get("identity_required", False))


@router.get("/sessions/search")
def search_sessions(q: str) -> dict:
    """Must be defined BEFORE /sessions/{sid}, otherwise 'search' is
    treated as a session ID and this route is shadowed (a real bug)."""
    db = repo.get_session()
    try:
        sessions = repo_extra.search_sessions(db, q)
        return {"query": q, "sessions": [{"id": s.id, "title": s.title} for s in sessions]}
    finally:
        db.close()


@router.get("/sessions/{sid}")
def get_session(sid: str) -> dict:
    db = repo.get_session()
    try:
        s = repo.get_session_row(db, sid)
        if not s:
            raise HTTPException(status_code=404, detail="Session not found")
        return {
            "id": s.id,
            "title": s.title,
            "messages": [
                {
                    "role": m.role,
                    "content": m.content,
                    "citations": json.loads(m.citations_json or "[]"),
                    "meta": json.loads(m.meta_json or "{}"),
                }
                for m in s.messages
            ],
        }
    finally:
        db.close()


@router.post("/sessions/{sid}/rename")
def rename_session(sid: str, payload: SessionRename) -> dict:
    db = repo.get_session()
    try:
        s = repo.get_session_row(db, sid)
        if not s:
            raise HTTPException(status_code=404, detail="Session not found")
        s.title = payload.title
        db.commit()
        return {"id": s.id, "title": s.title}
    finally:
        db.close()


@router.delete("/sessions/{sid}")
def delete_session(sid: str) -> dict:
    db = repo.get_session()
    try:
        if not repo.delete_session(db, sid):
            raise HTTPException(status_code=404, detail="Session not found")
        repo.log_audit(db, "session.delete", sid)
        return {"deleted": True}
    finally:
        db.close()


@router.get("/sessions/{sid}/export")
def export_session(sid: str, format: str = "json"):
    if format not in ("json", "md"):
        raise HTTPException(status_code=400, detail="format must be json or md")
    db = repo.get_session()
    try:
        s = repo.get_session_row(db, sid)
        if not s:
            raise HTTPException(status_code=404, detail="Session not found")
        msgs = [{"role": m.role, "content": m.content} for m in s.messages]
        if format == "md":
            body = f"# {s.title}\n\n" + "\n\n".join(
                f"**{m['role']}**: {m['content']}" for m in msgs
            )
            return Response(content=body, media_type="text/markdown")
        return {"id": s.id, "title": s.title, "messages": msgs}
    finally:
        db.close()
