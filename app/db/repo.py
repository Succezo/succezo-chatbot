"""Repository: small, explicit data-access functions over SQLAlchemy.

No business logic lives here — services call these, routers never touch
the ORM directly. ``get_engine``/``get_session`` are overridable so tests
can point the app at a temporary SQLite file.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from sqlalchemy import create_engine, event, func, text
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    AuditLog,
    Base,
    ChatSession,
    Document,
    Identity,
    IngestJob,
    Message,
    Setting,
)

logger = logging.getLogger("llama_rag")

_engine = None
_SessionLocal = None


def init_db(database_url: str) -> None:
    global _engine, _SessionLocal
    if database_url.startswith("sqlite:///"):
        Path(database_url[10:]).parent.mkdir(parents=True, exist_ok=True)
    _engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False} if database_url.startswith("sqlite") else {},
    )
    if database_url.startswith("sqlite"):

        @event.listens_for(_engine, "connect")
        def _sqlite_pragmas(dbapi_connection, connection_record):  # noqa: ARG001
            # FK enforcement was missing in v1.1: deletes of a session
            # left orphan messages in the DB if cascade ever failed.
            # v1.7 audit P2: WAL + busy_timeout so concurrent writers
            # (ingest workers + chat + admin) wait instead of hitting
            # "database is locked" immediately.
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    Base.metadata.create_all(_engine)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
    _ensure_identity_column()


def _ensure_identity_column() -> None:
    """v1.7 migration for pre-existing databases: create_all creates
    the new identities table but does not add a column to the old
    sessions table, so add sessions.identity_id here if missing.
    Idempotent; a failure here must not break startup on a DB that
    already has the column (hence the inspector check, not blind
    ALTER)."""
    if _engine is None:
        return
    try:
        from sqlalchemy import inspect

        cols = {c["name"] for c in inspect(_engine).get_columns("sessions")}
        if "identity_id" not in cols:
            with _engine.begin() as conn:
                conn.execute(text("ALTER TABLE sessions ADD COLUMN identity_id VARCHAR"))
    except Exception as e:
        # v1.7 audit P1: previously swallowed silently, so startup
        # succeeded and identity writes failed later with no cause.
        # Now it is logged; note SQLite ALTER cannot add the FK
        # constraint a fresh DB gets, so upgraded DBs have the column
        # + index (ensure_indexes) but no FK — documented in the audit.
        logger.warning("identity migration failed: %s", e)


def ensure_indexes() -> None:
    """Create indexes that create_all does not add to pre-existing tables
    (e.g. a v1.0/v1.1 DB upgraded in place). Idempotent by design."""
    if _engine is None:
        return
    with _engine.begin() as conn:
        for ddl in (
            "CREATE INDEX IF NOT EXISTS ix_sessions_updated_at ON sessions (updated_at)",
            "CREATE INDEX IF NOT EXISTS ix_messages_created_at ON messages (created_at)",
            "CREATE INDEX IF NOT EXISTS ix_escalations_created_at ON escalations (created_at)",
            "CREATE INDEX IF NOT EXISTS ix_audit_log_created_at ON audit_log (created_at)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_collection_hash "
            "ON documents (collection, content_hash)",
            "CREATE INDEX IF NOT EXISTS ix_sessions_identity_id ON sessions (identity_id)",
            # v1.7 audit P1: only Identity.key was unique, so a
            # phone-first and an email-first visit for the same person
            # created two rows and split their sessions. Partial
            # unique indexes (empty string excluded, since unset
            # fields store "") make each real identifier unique
            # without breaking rows that have none.
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_identities_login_name "
            "ON identities (login_name) WHERE login_name != ''",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_identities_phone "
            "ON identities (phone) WHERE phone != ''",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_identities_email "
            "ON identities (email) WHERE email != ''",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_identities_employee_id "
            "ON identities (employee_id) WHERE employee_id != ''",
        ):
            try:
                conn.execute(text(ddl))
            except Exception:
                # Duplicate (collection, hash) rows in an old DB would
                # block the unique index; the upsert logic still dedupes
                # going forward, so do not fail startup over it.
                pass


def get_session() -> Session:
    if _SessionLocal is None:
        from app.core.config import get_settings

        init_db(get_settings().database_url)
    assert _SessionLocal is not None
    return _SessionLocal()


# -- settings (UI overrides) ---------------------------------------------
def get_all_settings(db: Session) -> dict:
    return {r.key: json.loads(r.value_json) for r in db.query(Setting).all()}


def set_settings(db: Session, patch: dict) -> dict:
    for k, v in patch.items():
        row = db.query(Setting).filter_by(key=k).first()
        if row:
            row.value_json = json.dumps(v)
        else:
            db.add(Setting(key=k, value_json=json.dumps(v)))
    db.commit()
    return get_all_settings(db)


# -- identities ----------------------------------------------------------
def list_identities(db: Session, limit: int = 50, offset: int = 0) -> list[Identity]:
    return db.query(Identity).order_by(Identity.updated_at.desc()).limit(limit).offset(offset).all()


def search_identities(db: Session, q: str, limit: int = 50, offset: int = 0) -> list[Identity]:
    # v1.7 audit P1: search previously ignored offset, so search
    # pagination was broken even though the plain list was capped.
    like = f"%{q}%"
    return (
        db.query(Identity)
        .filter(
            (Identity.display_name.like(like))
            | (Identity.login_name.like(like))
            | (Identity.customer_name.like(like))
            | (Identity.phone.like(like))
            | (Identity.email.like(like))
            | (Identity.employee_id.like(like))
        )
        .order_by(Identity.updated_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def count_identity_sessions(db: Session, identity_id: str) -> int:
    return db.query(ChatSession).filter_by(identity_id=identity_id).count()


def list_identities_with_counts(
    db: Session, limit: int = 50, offset: int = 0
) -> list[tuple[Identity, int]]:
    """One GROUP BY query, not one COUNT per identity (v1.7 audit P1:
    the list page ran up to 200 COUNTs)."""
    rows = (
        db.query(Identity, func.count(ChatSession.id))
        .outerjoin(ChatSession, ChatSession.identity_id == Identity.id)
        .group_by(Identity.id)
        .order_by(Identity.updated_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return [(i, int(c)) for i, c in rows]


def identity_sessions(db: Session, identity_id: str) -> list[ChatSession]:
    return (
        db.query(ChatSession)
        .filter_by(identity_id=identity_id)
        .order_by(ChatSession.updated_at.desc())
        .all()
    )


def identity_sessions_with_counts(db: Session, identity_id: str) -> list[tuple[ChatSession, int]]:
    """Detail view: one GROUP BY query instead of len(s.messages)
    lazy-loading every session (v1.7 audit P1)."""
    rows = (
        db.query(ChatSession, func.count(Message.id))
        .outerjoin(Message, Message.session_id == ChatSession.id)
        .filter(ChatSession.identity_id == identity_id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.updated_at.desc())
        .all()
    )
    return [(s, int(c)) for s, c in rows]


# -- sessions / messages ---------------------------------------------------
def create_session(
    db: Session, title: str = "New chat", identity_id: str | None = None
) -> ChatSession:
    s = ChatSession(title=title, identity_id=identity_id)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def list_sessions(db: Session) -> list[ChatSession]:
    return db.query(ChatSession).order_by(ChatSession.updated_at.desc()).all()


def list_sessions_with_counts(
    db: Session, limit: int = 50, offset: int = 0
) -> list[tuple[ChatSession, int]]:
    """One query, not N+1: v1.1 loaded every session's messages just to
    count them (len(s.messages) per row)."""
    rows = (
        db.query(ChatSession, func.count(Message.id))
        .outerjoin(Message, Message.session_id == ChatSession.id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.updated_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return [(s, int(c)) for s, c in rows]


def get_session_row(db: Session, sid: str) -> ChatSession | None:
    return db.query(ChatSession).filter_by(id=sid).first()


def delete_session(db: Session, sid: str) -> bool:
    # v1.7 audit P1: Feedback/Escalation session_id are plain strings,
    # not FKs, so session delete left orphan feedback/escalations
    # that analytics still counted. Delete them explicitly first.
    from app.db.models import Escalation, Feedback

    row = get_session_row(db, sid)
    if not row:
        return False
    db.query(Feedback).filter_by(session_id=sid).delete()
    db.query(Escalation).filter_by(session_id=sid).delete()
    db.delete(row)
    db.commit()
    return True


def add_message(
    db: Session,
    session_id: str,
    role: str,
    content: str,
    citations: list | None = None,
    meta: dict | None = None,
) -> Message:
    m = Message(
        session_id=session_id,
        role=role,
        content=content,
        citations_json=json.dumps(citations or []),
        meta_json=json.dumps(meta or {}),
    )
    db.add(m)
    sess = get_session_row(db, session_id)
    if sess:
        sess.updated_at = time.time()
        if role == "user" and sess.title == "New chat":
            sess.title = (content.strip().split("\n")[0] or "New chat")[:60]
    db.commit()
    db.refresh(m)
    return m


def add_conversation_turn(
    db: Session,
    session_id: str,
    user_content: str,
    assistant_content: str,
    citations: list | None = None,
    meta: dict | None = None,
) -> tuple[Message, Message]:
    """Atomic chat turn (P1): v1.1 committed the user message and the
    assistant message in two separate commits, so a crash between them
    left an orphan user message with no answer. This commits both in
    one transaction, rolling back on any failure."""
    try:
        user_m = Message(
            session_id=session_id,
            role="user",
            content=user_content,
            citations_json="[]",
            meta_json="{}",
        )
        assistant_m = Message(
            session_id=session_id,
            role="assistant",
            content=assistant_content,
            citations_json=json.dumps(citations or []),
            meta_json=json.dumps(meta or {}),
        )
        db.add(user_m)
        db.add(assistant_m)
        sess = get_session_row(db, session_id)
        if sess:
            sess.updated_at = time.time()
            if sess.title == "New chat":
                sess.title = (user_content.strip().split("\n")[0] or "New chat")[:60]
        db.commit()
        db.refresh(user_m)
        db.refresh(assistant_m)
        return user_m, assistant_m
    except Exception:
        db.rollback()
        raise


# -- documents / jobs / presets -------------------------------------------
def upsert_document(
    db: Session,
    collection: str,
    filename: str,
    content_hash: str,
    chunk_count: int,
    status: str = "done",
    error: str = "",
) -> Document:
    row = db.query(Document).filter_by(content_hash=content_hash, collection=collection).first()
    if row:
        row.chunk_count, row.status, row.error = chunk_count, status, error
    else:
        row = Document(
            collection=collection,
            filename=filename,
            content_hash=content_hash,
            chunk_count=chunk_count,
            status=status,
            error=error,
        )
        db.add(row)
    try:
        db.commit()
    except Exception as e:
        # v1.7 audit P1: check-then-insert race — two concurrent
        # ingests could both miss, then the loser got a 500 and a
        # poisoned session (PendingRollbackError on later files).
        # Roll back, re-read the winner's row, and update it instead.
        from sqlalchemy.exc import IntegrityError

        db.rollback()
        if not isinstance(e, IntegrityError):
            raise
        row = db.query(Document).filter_by(content_hash=content_hash, collection=collection).first()
        if row is None:
            raise
        row.chunk_count, row.status, row.error = chunk_count, status, error
        db.commit()
    db.refresh(row)
    return row


def list_documents(
    db: Session, collection: str | None = None, limit: int | None = None, offset: int = 0
) -> list[Document]:
    """SQL pagination (v1.7 audit): previously the documents route
    loaded every document and sliced in Python, which is unbounded
    work on a large knowledge base. Callers that need all rows (ingest
    dedup, collection delete) still pass limit=None."""
    q = db.query(Document)
    if collection:
        q = q.filter_by(collection=collection)
    q = q.order_by(Document.created_at.desc())
    if offset:
        q = q.offset(offset)
    if limit is not None:
        q = q.limit(limit)
    return q.all()


def count_documents_by_collection(db: Session) -> dict[str, int]:
    """One GROUP BY query for /collections, instead of loading every
    document row and counting in Python (v1.7 audit)."""
    from sqlalchemy import func

    rows = (
        db.query(Document.collection, func.count(Document.id)).group_by(Document.collection).all()
    )
    return {name: int(n) for name, n in rows}


def delete_document(db: Session, doc_id: str) -> Document | None:
    row = db.query(Document).filter_by(id=doc_id).first()
    if row:
        db.delete(row)
        db.commit()
    return row


def create_job(db: Session, kind: str) -> IngestJob:
    job = IngestJob(kind=kind)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


_JOB_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"running", "error"},
    "running": {"done", "error"},
    "done": set(),
    "error": set(),
}


def update_job(
    db: Session, job_id: str, status: str, detail: dict | None = None, error: str = ""
) -> IngestJob | None:
    """State-machine guard (P1): v1.1 allowed any transition, so a late
    duplicate worker could move a done job back to running. Terminal
    states are terminal; same-status updates are idempotent no-ops."""
    row = db.query(IngestJob).filter_by(id=job_id).first()
    if not row:
        return None
    if status != row.status and status not in _JOB_TRANSITIONS.get(row.status, set()):
        raise ValueError(f"Invalid job transition {row.status} -> {status}")
    if status == row.status and detail is None and not error:
        return row
    row.status = status
    if detail is not None:
        row.detail_json = json.dumps(detail)
    row.error = error
    db.commit()
    db.refresh(row)
    return row


def list_jobs(db: Session, status: str | None = None, limit: int = 50) -> list[IngestJob]:
    q = db.query(IngestJob).order_by(IngestJob.created_at.desc())
    if status:
        q = q.filter_by(status=status)
    return q.limit(max(1, min(limit, 200))).all()


def reap_stale_jobs(db: Session, max_age_hours: int) -> int:
    """v1.7 audit P1: a job whose worker crashed stayed 'running'
    forever — the model has no heartbeat, and there was no list,
    retry or cancel endpoint at all. This operator-initiated reaper
    marks running jobs older than max_age_hours as error so they
    stop looking in-flight; it never touches pending/done/error
    jobs, and the threshold is explicit so a long legitimate ingest
    is not killed by an automatic timer."""
    cutoff = time.time() - max_age_hours * 3600
    rows = (
        db.query(IngestJob)
        .filter(IngestJob.status == "running", IngestJob.created_at < cutoff)
        .all()
    )
    for row in rows:
        row.status = "error"
        row.error = "Stale job reaped by operator (worker never reported back)"
    if rows:
        db.commit()
    return len(rows)


def log_audit(db: Session, action: str, resource: str = "", detail: str = "") -> None:
    """Best-effort audit write: an audit failure must not block the
    action it records, but must be visible in logs."""
    try:
        db.add(AuditLog(action=action, resource=resource, detail=detail[:1000]))
        db.commit()
    except Exception as e:  # noqa: BLE001 - audit must never break the action
        db.rollback()
        import logging

        logging.getLogger("llama_rag").warning("audit log failed for %s: %s", action, e)


def list_audit(db: Session, limit: int = 100, offset: int = 0) -> list[AuditLog]:
    return (
        db.query(AuditLog)
        .order_by(AuditLog.created_at.desc())
        .limit(min(limit, 500))
        .offset(offset)
        .all()
    )
