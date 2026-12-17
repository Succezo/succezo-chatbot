"""WhatsApp routes: mappings, escalations, provider send, settings (masked)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.schemas import WhatsAppMappingCreate
from app.core.security import require_api_key
from app.db import repo, repo_extra
from app.services.whatsapp import send_escalation

router = APIRouter(tags=["whatsapp"], dependencies=[Depends(require_api_key)])


def _mapping_dict(r) -> dict:
    return {
        "id": r.id,
        "trigger": r.trigger,
        "collection": r.collection,
        "phone_number": r.phone_number,
        "provider": r.provider,
        "template": r.template,
        "enabled": bool(r.enabled),
    }


def _esc_dict(r) -> dict:
    return {
        "id": r.id,
        "session_id": r.session_id,
        "question": r.question,
        "reason": r.reason,
        "phone_number": r.phone_number,
        "provider": r.provider,
        "wa_link": r.wa_link,
        "message": r.message,
        "status": r.status,
        "provider_response": r.provider_response,
    }


@router.get("/whatsapp/mappings")
def list_mappings() -> dict:
    db = repo.get_session()
    try:
        return {"mappings": [_mapping_dict(r) for r in repo_extra.list_mappings(db)]}
    finally:
        db.close()


@router.post("/whatsapp/mappings")
def create_mapping(payload: WhatsAppMappingCreate) -> dict:
    if payload.provider not in ("manual", "meta", "twilio"):
        raise HTTPException(status_code=400, detail="provider must be manual, meta or twilio")
    if payload.trigger not in (
        "no_evidence",
        "llm_unavailable",
        "fallback_extract",
        "low_score",
        "all_no_answer",
    ):
        raise HTTPException(status_code=400, detail="unknown trigger")
    db = repo.get_session()
    try:
        data = payload.model_dump()
        if not data["template"]:
            data["template"] = (
                "Hi, I asked: {question} — it could not answer. (session {session_id})"
            )
        row = repo_extra.create_mapping(db, data)
        return _mapping_dict(row)
    finally:
        db.close()


@router.delete("/whatsapp/mappings/{mapping_id}")
def delete_mapping(mapping_id: str) -> dict:
    db = repo.get_session()
    try:
        if not repo_extra.delete_mapping(db, mapping_id):
            raise HTTPException(status_code=404, detail="Mapping not found")
        return {"deleted": True}
    finally:
        db.close()


@router.get("/whatsapp/escalations")
def list_escalations(status: str | None = None, limit: int = 100, offset: int = 0) -> dict:
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    db = repo.get_session()
    try:
        rows = repo_extra.list_escalations(db, status, limit=limit, offset=offset)
        return {"escalations": [_esc_dict(r) for r in rows], "limit": limit, "offset": offset}
    finally:
        db.close()


@router.post("/whatsapp/escalations/{esc_id}/send")
def send_escalation_route(esc_id: str) -> dict:
    db = repo.get_session()
    try:
        esc = repo_extra.get_escalation(db, esc_id)
        if not esc:
            raise HTTPException(status_code=404, detail="Escalation not found")
        settings = repo.get_all_settings(db)
        result = send_escalation(db, esc, settings)
        repo.log_audit(db, "whatsapp.send", esc.id, result.get("status", ""))
        return {"id": esc.id, **result}
    finally:
        db.close()


@router.get("/whatsapp/settings")
def whatsapp_settings() -> dict:
    db = repo.get_session()
    try:
        settings = repo.get_all_settings(db)
        keys = [
            "whatsapp_routing_enabled",
            "whatsapp_provider",
            "whatsapp_admin_number",
            "whatsapp_template",
            "whatsapp_token_set",
            "whatsapp_phone_id",
        ]
        masked = repo_extra.mask_settings(settings)
        return {k: masked.get(k) for k in keys if k in masked or k in settings}
    finally:
        db.close()
