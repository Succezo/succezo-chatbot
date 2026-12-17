"""SQLAlchemy models with typed Mapped[] columns (mypy-friendly).

v1 schema is created with ``Base.metadata.create_all`` on startup (see
main.py). ``migrations/001_init.sql`` is the same schema as SQL for
operators who prefer to apply it manually.
"""

from __future__ import annotations

import time
import uuid

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _id() -> str:
    return uuid.uuid4().hex[:12]


class Identity(Base):
    """A person the system chats with, tracked across sessions (v1.7).

    One row per person, never one row per chat — that is what makes
    "stacking" work: a returning person's new sessions link to the
    same identity, so their concerns accumulate under one record.

    kind: "login" (a login name was supplied — no contact details
    asked), "customer" (name + phone and/or email), "employee"
    (company mode: employee_id instead of name/phone/email).
    "key" is the primary identifier (employee:/login:/email:/
    phone:/name:) and is unique, so a second visit with the same
    email, phone, employee id or login name resolves to this row
    instead of creating a duplicate. Matching is by any identifier,
    not just the key, and newly supplied details fill gaps in the
    existing row rather than overwriting what is already stored.
    """

    __tablename__ = "identities"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    key: Mapped[str] = mapped_column(String, unique=True, index=True)
    kind: Mapped[str] = mapped_column(String, default="customer")
    display_name: Mapped[str] = mapped_column(String, default="")
    login_name: Mapped[str] = mapped_column(String, default="", index=True)
    customer_name: Mapped[str] = mapped_column(String, default="")
    phone: Mapped[str] = mapped_column(String, default="", index=True)
    email: Mapped[str] = mapped_column(String, default="", index=True)
    employee_id: Mapped[str] = mapped_column(String, default="", index=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    sessions: Mapped[list["ChatSession"]] = relationship(back_populates="identity")


class ChatSession(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    title: Mapped[str] = mapped_column(String, default="New chat")
    identity_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("identities.id"), default=None, index=True
    )
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    identity: Mapped["Identity | None"] = relationship(back_populates="sessions")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="Message.created_at"
    )


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: uuid.uuid4().hex)
    session_id: Mapped[str] = mapped_column(String, ForeignKey("sessions.id"), index=True)
    role: Mapped[str] = mapped_column(String)
    content: Mapped[str] = mapped_column(Text)
    citations_json: Mapped[str] = mapped_column(Text, default="[]")
    meta_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    session: Mapped[ChatSession] = relationship(back_populates="messages")


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("collection", "content_hash", name="uq_documents_collection_hash"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    collection: Mapped[str] = mapped_column(String, index=True)
    filename: Mapped[str] = mapped_column(String)
    content_hash: Mapped[str] = mapped_column(String, index=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default="done")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Preset(Base):
    __tablename__ = "presets"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String, unique=True)
    config_json: Mapped[str] = mapped_column(Text, default="{}")


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}")


class IngestJob(Base):
    __tablename__ = "ingest_jobs"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    kind: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="pending")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


# --- v1.1: WhatsApp routing, feedback, templates, data sources ---------
class WhatsAppMapping(Base):
    """GUI-level mapping: trigger × collection -> WhatsApp destination.

    trigger: no_evidence | llm_unavailable | fallback_extract | low_score | all_no_answer
    collection: a collection name, or '*' for any collection.
    provider: meta | twilio | manual (wa.me link, no sending).
    """

    __tablename__ = "whatsapp_mappings"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    trigger: Mapped[str] = mapped_column(String)
    collection: Mapped[str] = mapped_column(String, default="*")
    phone_number: Mapped[str] = mapped_column(String)
    provider: Mapped[str] = mapped_column(String, default="manual")
    template: Mapped[str] = mapped_column(
        Text,
        default="Hi, I asked: {question} — it could not answer. (session {session_id})",
    )
    enabled: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Escalation(Base):
    """A no-answer event routed (or offered) to WhatsApp. ``status`` is
    never 'sent' unless a provider actually returned success."""

    __tablename__ = "escalations"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    session_id: Mapped[str] = mapped_column(String, default="")
    question: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(String, default="no_evidence")
    phone_number: Mapped[str] = mapped_column(String, default="")
    provider: Mapped[str] = mapped_column(String, default="manual")
    wa_link: Mapped[str] = mapped_column(Text, default="")
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String, default="pending_manual")
    provider_response: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    session_id: Mapped[str] = mapped_column(String, default="")
    message_id: Mapped[str] = mapped_column(String, default="")
    rating: Mapped[int] = mapped_column(Integer)  # 1 = down, 5 = up (stored as 1/5 for clarity)
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class PromptTemplate(Base):
    __tablename__ = "prompt_templates"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String, unique=True)
    template: Mapped[str] = mapped_column(Text)
    variables_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class AuditLog(Base):
    """Append-only audit trail for destructive/admin actions (v1.2).
    Not editable via any API route — only read via /admin/audit."""

    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    action: Mapped[str] = mapped_column(String, index=True)
    resource: Mapped[str] = mapped_column(String, default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    request_id: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)


class DataSource(Base):
    """A tabular file saved at ingest time, so analytical queries and
    re-indexing can reload it (v1.0 discarded the file after indexing)."""

    __tablename__ = "data_sources"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    collection: Mapped[str] = mapped_column(String, index=True)
    filename: Mapped[str] = mapped_column(String)
    file_path: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
