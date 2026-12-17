"""Admin routes: feedback, search, templates, chunks, analytics,
config export/import, backup, document delete/reindex, model download.

All routes require the same API-key dependency as the rest of /api/v1.
Secrets are never returned in config export (see repo_extra.mask_settings).
"""

from __future__ import annotations

import io
import json
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.schemas import FeedbackCreate, PromptTemplateCreate
from app.core.config import get_settings
from app.core.security import require_api_key, require_main_api_key
from app.db import repo, repo_extra
from app.db.models import ChatSession, Document, PromptTemplate
from app.rag.chunking import ChunkConfig, chunk_text
from app.rag.embeddings import get_embedder
from app.rag.loaders import load_document
from app.rag.vectorstore import get_vectorstore

router = APIRouter(tags=["admin"], dependencies=[Depends(require_api_key)])

_DOWNLOAD_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="model-download")


@router.post("/feedback")
def submit_feedback(payload: FeedbackCreate) -> dict:
    db = repo.get_session()
    try:
        row = repo_extra.add_feedback(
            db, payload.session_id, payload.message_id, payload.rating, payload.comment
        )
        return {"id": row.id, "rating": row.rating}
    finally:
        db.close()


@router.get("/admin/analytics")
def admin_analytics() -> dict:
    db = repo.get_session()
    try:
        return repo_extra.analytics(db)
    finally:
        db.close()


@router.get("/admin/audit")
def admin_audit(limit: int = 100, offset: int = 0) -> dict:
    """Read-only audit trail (no route writes to audit_log)."""
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    db = repo.get_session()
    try:
        rows = repo.list_audit(db, limit, offset)
        return {
            "audit": [
                {
                    "id": r.id,
                    "action": r.action,
                    "resource": r.resource,
                    "detail": r.detail,
                    "created_at": r.created_at,
                }
                for r in rows
            ],
            "limit": limit,
            "offset": offset,
        }
    finally:
        db.close()


class ReapJobsRequest(BaseModel):
    max_age_hours: int = Field(default=24, ge=1, le=720)


@router.post("/admin/maintenance/reap-jobs")
def reap_jobs(payload: ReapJobsRequest) -> dict:
    """Mark running ingest jobs older than max_age_hours as error.
    Operator-initiated only — no automatic timer, so a long
    legitimate ingest is never killed by surprise."""
    db = repo.get_session()
    try:
        count = repo.reap_stale_jobs(db, payload.max_age_hours)
        repo.log_audit(
            db, "reap_jobs", "jobs", f"reaped={count} max_age_hours={payload.max_age_hours}"
        )
        return {"reaped": count, "max_age_hours": payload.max_age_hours}
    finally:
        db.close()


class PruneSessionsRequest(BaseModel):
    days: int = Field(default=90, ge=1, le=3650)


@router.post("/admin/maintenance/prune-sessions")
def prune_sessions(payload: PruneSessionsRequest) -> dict:
    """Enterprise data retention: delete chat sessions (and their
    messages, via cascade) not updated in the last ``days`` days.
    Audit-logged; returns the count pruned. This is the retention
    control enterprise deployments expect — previously sessions grew
    forever with no operator control at all."""
    cutoff = time.time() - payload.days * 86400
    db = repo.get_session()
    try:
        rows = db.query(ChatSession).filter(ChatSession.updated_at < cutoff).all()
        count = len(rows)
        # v1.7 audit P1: prune previously left orphan Feedback/
        # Escalation rows (plain-string session_id, no FK), which
        # analytics kept counting. Delete them explicitly, batched.
        if count:
            from app.db.models import Escalation, Feedback

            ids = [r.id for r in rows]
            db.query(Feedback).filter(Feedback.session_id.in_(ids)).delete(
                synchronize_session=False
            )
            db.query(Escalation).filter(Escalation.session_id.in_(ids)).delete(
                synchronize_session=False
            )
            for row in rows:
                db.delete(row)
        db.commit()
        repo.log_audit(db, "prune_sessions", "sessions", f"pruned={count} days={payload.days}")
        return {"pruned": count, "days": payload.days}
    finally:
        db.close()


@router.get("/admin/config/export")
def export_config() -> dict:
    db = repo.get_session()
    try:
        s = get_settings()
        return {
            "yaml": s.yaml_config,
            "overrides": repo_extra.mask_settings(repo.get_all_settings(db)),
        }
    finally:
        db.close()


@router.post("/admin/config/import")
def import_config(payload: dict) -> dict:
    overrides = payload.get("overrides", {}) if isinstance(payload, dict) else {}
    # Never import a masked placeholder as a real secret.
    clean = {k: v for k, v in overrides.items() if v != "***set***"}
    from app.core.settings_validation import validate_patch

    _, unknown, error = validate_patch(clean)
    if error:
        raise HTTPException(status_code=400, detail=error)
    db = repo.get_session()
    try:
        overrides_out = repo.set_settings(db, clean)
        repo.log_audit(db, "settings.import", "settings", ",".join(sorted(clean)))
        # v1.7 audit P1: previously returned raw, so importing one
        # harmless key leaked pre-existing tokens to the caller.
        return {"overrides": repo_extra.mask_settings(overrides_out), "unknown_keys": unknown}
    finally:
        db.close()


@router.get("/admin/backup", dependencies=[Depends(require_main_api_key)])
def backup() -> Response:
    db = repo.get_session()
    try:
        s = get_settings()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(
                "settings.json",
                json.dumps(repo_extra.mask_settings(repo.get_all_settings(db)), indent=2),
            )
            z.writestr(
                "BACKUP_README.txt",
                "Backup of settings (masked) + SQLite database only.\n"
                "NOT included: ChromaDB vector store (data_store/chroma),\n"
                "saved uploads (data_store/uploads), models, config files.\n"
                "Restore offline with scripts/restore_backup.py while the\n"
                "server is stopped, then re-ingest documents to rebuild\n"
                "the vector store from the saved uploads.\n",
            )
            db_path = (
                Path(s.database_url.replace("sqlite:///", ""))
                if s.database_url.startswith("sqlite:///")
                else None
            )
            if not (db_path and db_path.exists()):
                # v1.7 audit P1: previously a non-SQLite backup
                # silently contained settings only, and restore then
                # refused it with no explanation at backup time. Now
                # the zip itself carries the warning.
                z.writestr(
                    "BACKUP_WARNING.txt",
                    "WARNING: no database is in this backup because the "
                    "configured database is not SQLite (or the file was "
                    "missing). This backup contains settings only and "
                    "scripts/restore_backup.py will refuse it. Back up "
                    "the external database with its own tooling.\n",
                )
            if db_path and db_path.exists():
                # Hot copy via SQLite's backup API (v1.2 copied the live
                # file, which can be torn if a write lands mid-copy).
                import sqlite3
                import tempfile

                # v1.7 audit P2: temp file previously went to the
                # system /tmp (a shared 512 MB tmpfs that has filled
                # before); now it goes beside the data dir.
                with tempfile.NamedTemporaryFile(
                    delete=False, suffix=".db", dir=str(Path(s.data_dir))
                ) as tmp:
                    tmp_path = tmp.name
                try:
                    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                    dst = sqlite3.connect(tmp_path)
                    try:
                        src.backup(dst)
                        # v1.7 audit: with WAL enabled, a backup copy
                        # in WAL mode is not standalone (its -wal
                        # file is not in the zip, and deserialize/
                        # restore of a bare WAL file loses frames).
                        # Checkpoint to DELETE mode so the zip's
                        # app.db is complete on its own.
                        dst.execute("PRAGMA journal_mode=DELETE")
                    finally:
                        dst.close()
                        src.close()
                    z.write(tmp_path, "app.db")
                finally:
                    Path(tmp_path).unlink(missing_ok=True)
        buf.seek(0)
        return Response(
            content=buf.read(),
            media_type="application/zip",
            headers={"Content-Disposition": "attachment; filename=llama-rag-backup.zip"},
        )
    finally:
        db.close()


@router.get("/collections/{name}/chunks")
def collection_chunks(name: str, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    s = get_settings()
    store, _ = get_vectorstore(s.chroma_dir)
    rows = store.get_all(name) if hasattr(store, "get_all") else []
    total = len(rows)
    page = rows[offset : offset + limit]
    return {
        "collection": name,
        "total": total,
        "chunks": [
            {"id": r["id"], "text": r["text"][:500], "metadata": r["metadata"]} for r in page
        ],
    }


@router.delete("/collections/{name}/documents/{doc_id}")
def delete_document(name: str, doc_id: str) -> dict:
    db = repo.get_session()
    try:
        doc = db.query(Document).filter_by(id=doc_id, collection=name).first()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        s = get_settings()
        store, _ = get_vectorstore(s.chroma_dir)
        store.delete_where(name, {"doc_hash": doc.content_hash})
        # Fallback for chunks indexed before doc_hash existed: match by source filename.
        store.delete_where(name, {"source": doc.filename})
        db.delete(doc)
        db.commit()
        repo.log_audit(db, "document.delete", f"{name}/{doc_id}")
        return {"deleted": doc_id}
    finally:
        db.close()


@router.post("/collections/{name}/documents/{doc_id}/reindex")
def reindex_document(name: str, doc_id: str) -> dict:
    """Re-index a document from its saved upload (v1.0 discarded uploads,
    so re-index was impossible). Data documents are re-indexed from
    their DataSource file; document uploads from data_store/uploads/."""
    db = repo.get_session()
    try:
        doc = db.query(Document).filter_by(id=doc_id, collection=name).first()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        s = get_settings()
        upload_path = Path(s.data_dir) / "uploads" / f"{doc.content_hash}_{doc.filename}"
        if not upload_path.exists():
            # URL documents: the fetched bytes are saved under the
            # safe filename (a URL cannot be a path component), with
            # the fetched extension appended (v1.4.0 saved them without
            # one, so extensionless URLs could not be re-parsed).
            from app.core.security import safe_filename

            upload_path = (
                Path(s.data_dir) / "uploads" / f"{doc.content_hash}_{safe_filename(doc.filename)}"
            )
            if not upload_path.exists():
                matches = sorted((Path(s.data_dir) / "uploads").glob(f"{doc.content_hash}_*"))
                if matches:
                    upload_path = matches[0]
        if not upload_path.exists():
            raise HTTPException(
                status_code=409,
                detail="Original upload not saved (pre-v1.1 document); re-upload the file.",
            )
        content = upload_path.read_bytes()
        # Parse by the saved file's suffix, not the registry name: a URL
        # registry name may carry a query string or no extension at all,
        # while the saved file always carries the fetched extension.
        sections = load_document(upload_path.name, content)
        chunks = []
        for text, meta in sections:
            for ch in chunk_text(
                text, ChunkConfig(), {**meta, "source": doc.filename, "doc_hash": doc.content_hash}
            ):
                chunks.append(
                    {
                        "id": f"{doc.content_hash[:12]}:{ch.index}",
                        "text": ch.text,
                        "metadata": ch.metadata,
                    }
                )
        store, _ = get_vectorstore(s.chroma_dir)
        store.delete_where(name, {"doc_hash": doc.content_hash})
        embedder = get_embedder(s.embedding_kind, s.embedding_model)
        if chunks:
            store.add(
                name,
                [str(c["id"]) for c in chunks],
                [str(c["text"]) for c in chunks],
                embedder.embed([str(c["text"]) for c in chunks]),
                [dict(c["metadata"]) for c in chunks],
            )
        doc.chunk_count = len(chunks)
        db.commit()
        return {"reindexed": doc_id, "chunks": len(chunks)}
    finally:
        db.close()


@router.get("/prompt-templates")
def list_templates() -> dict:
    db = repo.get_session()
    try:
        rows = db.query(PromptTemplate).all()
        return {"templates": [{"id": r.id, "name": r.name, "template": r.template} for r in rows]}
    finally:
        db.close()


@router.post("/prompt-templates")
def create_template(payload: PromptTemplateCreate) -> dict:
    import re

    variables = sorted(set(re.findall(r"\{\{(\w+)\}\}", payload.template)))
    db = repo.get_session()
    try:
        existing = db.query(PromptTemplate).filter_by(name=payload.name).first()
        if existing:
            existing.template = payload.template
            existing.variables_json = json.dumps(variables)
            db.commit()
            return {"id": existing.id, "name": existing.name, "variables": variables}
        row = PromptTemplate(
            name=payload.name, template=payload.template, variables_json=json.dumps(variables)
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {"id": row.id, "name": row.name, "variables": variables}
    finally:
        db.close()


@router.post("/models/download")
def download_model(repo_id: str, filename: str) -> dict:
    """Start a background GGUF download (huggingface-hub). Returns a job
    ID to poll via /ingest/jobs/{id}. If huggingface-hub is missing, the
    job fails with a clear message instead of pretending to download."""
    # Path-traversal / SSRF-adjacent validation: repo_id must be a plain
    # owner/name, filename a plain .gguf basename — v1.1 passed both
    # straight to snapshot_download unchecked.
    import re

    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo_id or ""):
        raise HTTPException(status_code=400, detail="repo_id must be owner/name")
    if Path(filename).name != filename or not filename.endswith(".gguf"):
        raise HTTPException(status_code=400, detail="filename must be a plain .gguf basename")
    db = repo.get_session()
    try:
        job = repo.create_job(db, "model_download")
    finally:
        db.close()

    def _run():
        db2 = repo.get_session()
        try:
            repo.update_job(db2, job.id, "running", {"repo": repo_id, "filename": filename})
            from huggingface_hub import snapshot_download

            s = get_settings()
            path = snapshot_download(repo_id, allow_patterns=[filename], local_dir=s.models_dir)
            repo.update_job(db2, job.id, "done", {"path": str(path)})
        except Exception as e:
            try:
                repo.update_job(db2, job.id, "error", error=str(e))
            except ValueError:
                pass  # job already terminal; original error is in logs
        finally:
            db2.close()

    # Bounded pool (v1.2 used an unbounded thread per download).
    _DOWNLOAD_EXECUTOR.submit(_run)
    return {"job_id": job.id, "status": "pending"}
