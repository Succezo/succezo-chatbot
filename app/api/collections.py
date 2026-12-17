"""Collection routes: list, create (implicit on first ingest), delete, documents."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.schemas import CollectionCreate
from app.core.config import get_settings
from app.core.security import require_api_key
from app.db import repo
from app.rag.vectorstore import get_vectorstore

router = APIRouter(tags=["collections"], dependencies=[Depends(require_api_key)])


@router.get("/collections")
def list_collections() -> dict:
    s = get_settings()
    store, backend = get_vectorstore(s.chroma_dir)
    db = repo.get_session()
    try:
        by_col = repo.count_documents_by_collection(db)
        return {
            "backend": backend,
            "collections": [
                {"name": c, "chunks": store.count(c), "documents": by_col.get(c, 0)}
                for c in store.list_collections()
            ]
            or [{"name": "default", "chunks": 0, "documents": 0}],
        }
    finally:
        db.close()


@router.post("/collections")
def create_collection(payload: CollectionCreate) -> dict:
    # Collections are created lazily on first ingest; this endpoint just
    # validates the name and reports the (empty) collection.
    if "/" in payload.name or ".." in payload.name:
        raise HTTPException(status_code=400, detail="Invalid collection name")
    return {"name": payload.name, "chunks": 0, "documents": 0}


@router.delete("/collections/{name}")
def delete_collection(name: str) -> dict:
    s = get_settings()
    store, _ = get_vectorstore(s.chroma_dir)
    store.delete_collection(name)
    db = repo.get_session()
    try:
        for d in repo.list_documents(db, name):
            repo.delete_document(db, d.id)
        repo.log_audit(db, "collection.delete", name)
    finally:
        db.close()
    return {"deleted": name}


@router.get("/collections/{name}/documents")
def collection_documents(name: str, limit: int = 100, offset: int = 0) -> dict:
    # v1.1 returned every document in the collection, unbounded.
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    db = repo.get_session()
    try:
        docs = repo.list_documents(db, name, limit=limit, offset=offset)
        return {
            "collection": name,
            "limit": limit,
            "offset": offset,
            "documents": [
                {
                    "id": d.id,
                    "filename": d.filename,
                    "chunks": d.chunk_count,
                    "status": d.status,
                    "error": d.error,
                }
                for d in docs
            ],
        }
    finally:
        db.close()
