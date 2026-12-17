"""v1.1 repository helpers: WhatsApp, feedback, templates, data sources.

Kept in a separate module so repo.py stays readable; services and
routers import from here for the new tables.
"""

from __future__ import annotations

from app.db.models import DataSource, Escalation, Feedback, WhatsAppMapping


def mask_settings(settings: dict) -> dict:
    """Return settings with any secret-looking value replaced by a flag.
    Keys containing token/secret/api_key never leave the backend in full."""
    from typing import Any

    out: dict[str, Any] = {}
    for k, v in settings.items():
        low = k.lower()
        if "token" in low or "secret" in low or low.endswith("api_key"):
            out[k] = "***set***" if v else ""
            out[f"{k}_set"] = bool(v)
        else:
            out[k] = v
    return out


def list_mappings(db):
    return db.query(WhatsAppMapping).order_by(WhatsAppMapping.created_at).all()


def create_mapping(db, payload: dict) -> WhatsAppMapping:
    row = WhatsAppMapping(**payload)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def delete_mapping(db, mapping_id: str) -> bool:
    row = db.query(WhatsAppMapping).filter_by(id=mapping_id).first()
    if not row:
        return False
    db.delete(row)
    db.commit()
    return True


def list_escalations(db, status: str | None = None, limit: int | None = None, offset: int = 0):
    q = db.query(Escalation).order_by(Escalation.created_at.desc())
    if status:
        q = q.filter_by(status=status)
    if offset:
        q = q.offset(offset)
    if limit is not None:
        q = q.limit(limit)
    return q.all()


def get_escalation(db, esc_id: str) -> Escalation | None:
    return db.query(Escalation).filter_by(id=esc_id).first()


def add_feedback(db, session_id: str, message_id: str, rating: int, comment: str) -> Feedback:
    row = Feedback(session_id=session_id, message_id=message_id, rating=rating, comment=comment)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def search_sessions(db, query: str):
    from app.db.models import ChatSession, Message

    q = f"%{query}%"
    sessions = (
        db.query(ChatSession)
        .join(Message, Message.session_id == ChatSession.id)
        .filter(Message.content.like(q))
        .distinct()
        .order_by(ChatSession.updated_at.desc())
        .all()
    )
    return sessions


def analytics(db) -> dict:
    from app.db.models import ChatSession, Escalation, Feedback, Message

    sessions = db.query(ChatSession).count()
    messages = db.query(Message).count()
    assistant = db.query(Message).filter_by(role="assistant").count()
    escalations = db.query(Escalation).count()
    sent = db.query(Escalation).filter_by(status="sent").count()
    feedback_rows = db.query(Feedback).all()
    avg_rating = (
        round(sum(f.rating for f in feedback_rows) / len(feedback_rows), 2)
        if feedback_rows
        else None
    )
    return {
        "sessions": sessions,
        "messages": messages,
        "assistant_messages": assistant,
        "escalations": escalations,
        "escalations_sent": sent,
        "feedback_count": len(feedback_rows),
        "feedback_avg_rating": avg_rating,
    }


def upsert_data_source(db, collection: str, filename: str, file_path: str) -> DataSource:
    row = db.query(DataSource).filter_by(collection=collection, filename=filename).first()
    if row:
        row.file_path = file_path
    else:
        row = DataSource(collection=collection, filename=filename, file_path=file_path)
        db.add(row)
    db.commit()
    db.refresh(row)
    return row
