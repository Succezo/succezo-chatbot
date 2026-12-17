"""Ingest routes: documents (multipart), tabular data, job polling."""

from __future__ import annotations

import base64
import json
from typing import cast

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.api.schemas import DataIngestRequest, UrlIngestRequest
from app.core.config import get_settings
from app.core.security import (
    require_api_key,
    safe_filename,
    validate_magic_header,
    validate_upload,
)
from app.data.csv_json_ingest import rows_to_documents
from app.data.schema_inference import load_dataframe, preview
from app.db import repo
from app.rag.chunking import ChunkConfig, ChunkStrategy
from app.services.ingest_service import IngestService

router = APIRouter(tags=["ingest"], dependencies=[Depends(require_api_key)])


def _service() -> IngestService:
    s = get_settings()
    return IngestService(
        repo.get_session,
        s.chroma_dir,
        s.embedding_kind,
        s.embedding_model,
        uploads_dir=f"{s.data_dir}/uploads",
    )


async def _read_upload_limited(f: UploadFile, max_bytes: int) -> bytes:
    """Chunked read with a hard cap (P1): v1.1 awaited f.read() with no
    cap, so a multi-GB upload was fully buffered before the size check
    ran. This aborts at the limit."""
    chunks, total = [], 0
    while True:
        part = await f.read(1024 * 1024)
        if not part:
            break
        total += len(part)
        if total > max_bytes:
            raise HTTPException(
                status_code=413, detail=f"File exceeds {max_bytes // (1024 * 1024)} MB limit"
            )
        chunks.append(part)
    return b"".join(chunks)


@router.post("/ingest/documents")
async def ingest_documents(
    collection: str = Form("default"),
    chunk_size: int = Form(800),
    chunk_overlap: int = Form(100),
    strategy: str = Form("recursive"),
    files: list[UploadFile] = File(...),
) -> dict:
    s = get_settings()
    # Form params were unvalidated in v1.1: a bad strategy silently fell
    # back to recursive, and a negative chunk_size broke chunking later.
    # Chunking implements exactly these four (chunking.py); v1.2 wrongly
    # allowed eleven, so the other seven silently fell back to recursive.
    import re as _re

    if not _re.match(r"^[A-Za-z0-9_-]+$", collection):
        raise HTTPException(status_code=400, detail=f"invalid collection name: {collection!r}")
    if strategy not in {"recursive", "fixed", "sentence", "semantic"}:
        raise HTTPException(status_code=400, detail=f"Unknown chunk strategy: {strategy!r}")
    if not 200 <= chunk_size <= 4000:
        raise HTTPException(status_code=400, detail="chunk_size must be 200..4000")
    if not 0 <= chunk_overlap <= 500:
        raise HTTPException(status_code=400, detail="chunk_overlap must be 0..500")
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="At most 20 files per request")
    payload = []
    for f in files:
        content = await _read_upload_limited(f, s.max_upload_mb * 1024 * 1024)
        validate_upload(f.filename or "upload", len(content), s.max_upload_mb)
        from pathlib import Path

        validate_magic_header(content, Path(f.filename or "upload").suffix.lower())
        payload.append((safe_filename(f.filename or "upload"), content))
    db = repo.get_session()
    try:
        job = repo.create_job(db, "documents")
    finally:
        db.close()
    svc = _service()
    svc.run_in_background(
        svc.ingest_documents,
        job.id,
        collection,
        payload,
        ChunkConfig(
            strategy=cast(ChunkStrategy, strategy),
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        ),
    )
    return {"job_id": job.id, "status": "pending", "files": [p[0] for p in payload]}


@router.post("/ingest/url")
def ingest_url(payload: UrlIngestRequest) -> dict:
    """Fetch a web page and index it. The fetch itself is synchronous
    (so a bad URL, an SSRF refusal, a non-200 status or an unsupported
    type returns 400/413 immediately instead of a failed background
    job); only the chunking/embedding runs in the background job, like
    file uploads. Citations for the result carry the full URL."""
    s = get_settings()
    if not 200 <= payload.chunk_size <= 4000:
        raise HTTPException(status_code=400, detail="chunk_size must be 200..4000")
    if not 0 <= payload.chunk_overlap <= 500:
        raise HTTPException(status_code=400, detail="chunk_overlap must be 0..500")
    from app.rag.url_ingest import UrlIngestError, fetch_url

    try:
        final_url, content, ext = fetch_url(payload.url, allow_private=s.url_ingest_allow_private)
    except UrlIngestError as e:
        status = 413 if "exceeds" in str(e) else 400
        raise HTTPException(status_code=status, detail=str(e)) from e
    db = repo.get_session()
    try:
        job = repo.create_job(db, "url")
    finally:
        db.close()
    svc = _service()
    svc.run_in_background(
        svc.ingest_url,
        job.id,
        payload.collection,
        final_url,
        content,
        ext,
        ChunkConfig(
            strategy=cast(ChunkStrategy, payload.strategy),
            chunk_size=payload.chunk_size,
            chunk_overlap=payload.chunk_overlap,
        ),
    )
    return {"job_id": job.id, "status": "pending", "url": final_url}


@router.post("/ingest/data")
def ingest_data(payload: DataIngestRequest) -> dict:
    if payload.content_base64:
        try:
            raw = base64.b64decode(payload.content_base64, validate=True)
        except Exception as e:
            raise HTTPException(status_code=400, detail="content_base64 is not valid base64") from e
    elif payload.content_text:
        raw = payload.content_text.encode()
    else:
        raise HTTPException(status_code=400, detail="content_base64 or content_text required")
    # v1.1 applied no size cap to base64 data ingest at all.
    s0 = get_settings()
    if len(raw) > s0.max_upload_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Data exceeds {s0.max_upload_mb} MB limit")
    try:
        df, info = load_dataframe(payload.filename, raw)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not parse data file: {e}") from e
    docs = rows_to_documents(
        df,
        payload.text_columns,
        payload.metadata_columns,
        payload.id_column,
        payload.template,
        payload.qa_question,
        payload.qa_answer,
        payload.group_by,
        source=payload.filename,
    )
    # Save the raw file + register a DataSource so analytical queries
    # (chat_service._analytical) and re-indexing can reload it later.
    from pathlib import Path

    from app.db import repo_extra

    s = get_settings()
    uploads = Path(s.data_dir) / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    saved = uploads / safe_filename(payload.filename)
    saved.write_bytes(raw)
    db = repo.get_session()
    try:
        repo_extra.upsert_data_source(db, payload.collection, payload.filename, str(saved))
        job = repo.create_job(db, "data")
    finally:
        db.close()
    svc = _service()
    svc.run_in_background(
        svc.ingest_data_documents, job.id, payload.collection, docs, payload.filename
    )
    return {
        "job_id": job.id,
        "status": "pending",
        "rows": len(df),
        "preview": preview(df),
        "schema": info,
    }


@router.get("/ingest/jobs")
def list_jobs(status: str | None = None, limit: int = 50) -> dict:
    """v1.7 audit P1: previously a stuck job was only findable if
    the caller had kept its id. Now jobs are listable by status."""
    db = repo.get_session()
    try:
        rows = repo.list_jobs(db, status, limit)
        return {
            "jobs": [
                {
                    "id": j.id,
                    "kind": j.kind,
                    "status": j.status,
                    "created_at": j.created_at,
                    "error": j.error,
                }
                for j in rows
            ]
        }
    finally:
        db.close()


@router.get("/ingest/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    db = repo.get_session()
    try:
        from app.db.models import IngestJob

        job = db.query(IngestJob).filter_by(id=job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {
            "id": job.id,
            "kind": job.kind,
            "status": job.status,
            "detail": json.loads(job.detail_json or "{}"),
            "error": job.error,
        }
    finally:
        db.close()
