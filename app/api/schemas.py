"""Pydantic v2 request/response models for /api/v1."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from app.llm.params import LoadParams

_COLLECTION_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class IdentityFields(BaseModel):
    """Optional identity on any chat/session request (v1.7). If
    identity_id is given it wins; otherwise these fields resolve to
    (or create) an identity. All optional so anonymous chats keep
    working when identity capture is not required."""

    identity_id: str | None = None
    login_name: str | None = Field(default=None, max_length=120)
    customer_name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=200)
    employee_id: str | None = Field(default=None, max_length=60)


class ChatRequest(IdentityFields):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=20000)
    collections: list[str] = Field(default_factory=lambda: ["default"], max_length=10)
    mode: str | None = None  # chat | rag | rag_strict
    overrides: dict = Field(default_factory=dict)

    @field_validator("message")
    @classmethod
    def _message_not_blank(cls, v: str) -> str:
        # v1.1 accepted whitespace-only messages (min_length counts spaces).
        if not v.strip():
            raise ValueError("message must not be blank")
        return v

    @field_validator("mode")
    @classmethod
    def _mode_allowed(cls, v: str | None) -> str | None:
        if v is not None and v not in ("chat", "rag", "rag_strict"):
            raise ValueError(f"invalid mode: {v!r}")
        return v

    @field_validator("collections")
    @classmethod
    def _collection_names(cls, v: list[str]) -> list[str]:
        for name in v:
            if not _COLLECTION_RE.match(name):
                raise ValueError(f"invalid collection name: {name!r}")
        return v


class SessionCreate(IdentityFields):
    title: str = Field(default="New chat", max_length=120)


class IdentityCreate(IdentityFields):
    pass


class SessionRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class ModelLoadRequest(BaseModel):
    model: str = Field(min_length=1, max_length=500)
    load: LoadParams = Field(default_factory=LoadParams)

    @field_validator("model")
    @classmethod
    def _model_no_traversal(cls, v: str) -> str:
        # Runner also enforces this; rejecting early gives a clean 422.
        if ".." in Path(v).parts:
            raise ValueError("model path must not contain '..'")
        return v


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class DataIngestRequest(BaseModel):
    collection: str = "default"
    filename: str = "data.csv"

    @field_validator("collection")
    @classmethod
    def _collection_name(cls, v: str) -> str:
        # v1.7 audit P2: data ingest (and form documents ingest)
        # accepted any collection string while chat/URL ingest
        # validated ^[A-Za-z0-9_-]+$; unify on the strict form.
        if not _COLLECTION_RE.match(v):
            raise ValueError(f"invalid collection name: {v!r}")
        return v

    @field_validator("filename")
    @classmethod
    def _filename_basename(cls, v: str) -> str:
        if Path(v).name != v or "/" in v or "\\" in v:
            raise ValueError("filename must be a plain basename")
        return v

    content_base64: str | None = None
    content_text: str | None = None
    text_columns: list[str] | None = None
    metadata_columns: list[str] | None = None
    id_column: str | None = None
    template: str | None = None
    qa_question: str | None = None
    qa_answer: str | None = None
    group_by: str | None = None


class UrlIngestRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    collection: str = "default"
    chunk_size: int = 800
    chunk_overlap: int = 100
    strategy: str = "recursive"

    @field_validator("collection")
    @classmethod
    def _collection_name(cls, v: str) -> str:
        if not _COLLECTION_RE.match(v):
            raise ValueError(f"invalid collection name: {v!r}")
        return v

    @field_validator("strategy")
    @classmethod
    def _strategy_allowed(cls, v: str) -> str:
        if v not in ("recursive", "fixed", "sentence", "semantic"):
            raise ValueError(f"invalid chunk strategy: {v!r}")
        return v


class PresetCreate(BaseModel):
    name: str = Field(min_length=1)
    config: dict = Field(default_factory=dict)


class ChatResponse(BaseModel):
    answer: str
    citations: list[dict] = Field(default_factory=list)
    backend: str
    mode: str
    metrics: dict = Field(default_factory=dict)
    debug: dict = Field(default_factory=dict)
    session_id: str
    whatsapp_escalation: dict | None = None


class WhatsAppMappingCreate(BaseModel):
    trigger: str
    collection: str = "*"
    phone_number: str = Field(min_length=1)
    provider: str = "manual"
    template: str = ""
    enabled: bool = True


class FeedbackCreate(BaseModel):
    session_id: str = ""
    message_id: str = ""
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=2000)


class PromptTemplateCreate(BaseModel):
    name: str = Field(min_length=1)
    template: str = Field(min_length=1)
