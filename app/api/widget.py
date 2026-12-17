"""Public embeddable-widget endpoints. Deliberately separate from the
authenticated /api/v1 chat routes.

Security model (read this before enabling):
- Disabled by default. The operator opts in with
  ``WIDGET_PUBLIC_CHAT_ENABLED=1`` in the environment (an env flag,
  not a UI toggle, because it opens an unauthenticated endpoint).
- The chat endpoint is rate-limited per IP (``WIDGET_RATE_LIMIT_PER_MIN``,
  default 60) on top of the global chat rate limit, and it only
  answers in grounded ``rag`` mode with the operator's default config.
  Client-supplied overrides (system prompt, mode, retrieval settings)
  are ignored, so a website visitor cannot reconfigure the bot.
- No API key is involved and none is accepted here: the widget never
  sees admin, settings, ingest or WhatsApp-management endpoints, which
  all still require the API key when one is configured.
- Website origins must be in the backend's ``CORS_ORIGINS`` or the
  browser blocks the widget's fetch; the widget.js script itself loads
  cross-origin like any <script> tag and needs no CORS.
- Sessions are anonymous visitor sessions (UUID ids). They contain
  only that visitor's chat, like the main chat's sessions.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from app.api.schemas import _COLLECTION_RE
from app.core.brand import BRAND
from app.core.config import get_settings
from app.core.security import RATE_LIMITER
from app.db import repo
from app.services.chat_service import ChatService, effective_config
from app.services.identity_service import resolve_payload_identity

router = APIRouter(tags=["widget"])  # no API-key dependency, by design


class WidgetChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    collections: list[str] = Field(default_factory=lambda: ["default"], max_length=5)
    session_id: str | None = None
    # Identity (v1.7): same fields as the main chat — login name, or
    # customer name/phone/email, or employee id in company mode.
    identity_id: str | None = None
    login_name: str | None = None
    customer_name: str | None = None
    phone: str | None = None
    email: str | None = None
    employee_id: str | None = None


def _check_collections(names: list[str]) -> None:
    """Collection names are validated in the route (not a Pydantic
    validator) so a bad name is a clean 422 from this endpoint."""
    for name in names:
        if not _COLLECTION_RE.match(name):
            raise HTTPException(status_code=422, detail=f"invalid collection name: {name!r}")


@router.get("/widget.js")
def widget_js() -> Response:
    path = Path(__file__).resolve().parents[1] / "widget" / "widget.js"
    return Response(content=path.read_text(), media_type="application/javascript")


@router.get("/widget/demo", response_class=HTMLResponse)
def widget_demo() -> str:
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        f"<title>{BRAND} widget demo</title></head>"
        f"<body><h1>{BRAND} embeddable widget demo</h1>"
        "<p>Click the chat bubble (bottom right).</p>"
        '<script src="/api/v1/widget.js" data-title="Succezo" '
        'data-welcome="Welcome to Succezo — ask about the demo documents."></script>'
        "</body></html>"
    )


@router.post("/widget/chat", response_model=None)
def widget_chat(payload: WidgetChatRequest, request: Request) -> dict | Response:
    # response_model=None: the 429 branch returns a raw Response, which
    # FastAPI cannot model as a Pydantic response field.
    s = get_settings()
    if not s.widget_public_chat_enabled:
        raise HTTPException(
            status_code=403,
            detail="Widget chat is not enabled (WIDGET_PUBLIC_CHAT_ENABLED=1 required)",
        )
    ip = request.client.host if request.client else "unknown"
    limit = s.widget_rate_limit_per_min if s.widget_rate_limit_per_min > 0 else 60
    if not RATE_LIMITER.check(f"widget:{ip}", limit):
        return Response(
            content='{"detail": "Widget rate limit exceeded. Retry later."}',
            status_code=429,
            media_type="application/json",
        )
    _check_collections(payload.collections)
    db = repo.get_session()
    try:
        cfg = effective_config(db, None)
        cfg["mode"] = "rag"  # grounded answers only; client cannot switch mode
        svc = ChatService(db)
        sid = payload.session_id
        # v1.7 audit P2: a caller-supplied session_id was accepted
        # for any session, so a guessed id could pollute an operator
        # chat. Widget continuation is now only for sessions the
        # widget itself created ("Widget chat"); anything else gets
        # a fresh widget session. Residual, documented: widget
        # sessions are public-visitor sessions — a guessed widget
        # id can still pollute that visitor's session, but the widget
        # never returns history, so it cannot leak it.
        existing = repo.get_session_row(db, sid) if sid else None
        if not existing or existing.title != "Widget chat":
            try:
                identity_id = resolve_payload_identity(db, payload)
            except LookupError as e:
                raise HTTPException(status_code=404, detail=str(e)) from e
            # v1.7 audit P2: the widget previously ignored
            # identity_required while the API chat enforced it.
            if bool(repo.get_all_settings(db).get("identity_required", False)) and not identity_id:
                raise HTTPException(
                    status_code=422,
                    detail="Identity capture is required (identity_required is on)",
                )
            sid = repo.create_session(db, "Widget chat", identity_id=identity_id).id
        assert sid is not None  # existing widget session, or just created
        result = svc.chat(sid, payload.message, payload.collections, cfg)
        return {
            "answer": result["answer"],
            "citations": result["citations"],
            "backend": result["backend"],
            "mode": result["mode"],
            "session_id": result["session_id"],
            "whatsapp_escalation": result.get("whatsapp_escalation"),
        }
    finally:
        db.close()
