"""Identity routes (v1.7): who is chatting, and all their chats.

POST /identities — capture (or resolve) a person. Login name alone
is enough; otherwise customer name + phone/email; employee mode
uses employee_id instead. A second call with the same identifier
returns the same row (created=false) with any new details filled in.
GET /identities — list, with session counts, searchable by q.
GET /identities/lookup?identifier= — returning-visitor lookup by
email, phone, employee id or login name.
GET /identities/{id} — the person plus every session stacked under
them, newest first, each with its message count.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.schemas import IdentityCreate
from app.core.security import require_api_key
from app.db import repo
from app.services.identity_service import (
    has_any_identifier,
    identity_fields,
    identity_to_dict,
    resolve_identity,
)

router = APIRouter(tags=["identities"], dependencies=[Depends(require_api_key)])


@router.post("/identities")
def create_identity(payload: IdentityCreate) -> dict:
    fields = identity_fields(
        login_name=payload.login_name,
        customer_name=payload.customer_name,
        phone=payload.phone,
        email=payload.email,
        employee_id=payload.employee_id,
    )
    if not has_any_identifier(fields):
        raise HTTPException(
            status_code=422,
            detail="Supply a login name, an employee id, or a customer name with phone/email",
        )
    db = repo.get_session()
    try:
        # A returning visitor may identify with email/phone alone —
        # that must resolve, not be rejected for a missing name. The
        # name+contact requirement applies only to a *new* customer.
        from app.services.identity_service import find_identity

        if not fields["employee_id"] and not fields["login_name"]:
            if not find_identity(db, fields):
                if not fields["customer_name"] or not (fields["phone"] or fields["email"]):
                    raise HTTPException(
                        status_code=422,
                        detail="Customer identity needs a name and a phone number or email",
                    )
        row, created = resolve_identity(db, fields)
        return {
            **identity_to_dict(row, repo.count_identity_sessions(db, row.id)),
            "created": created,
        }
    finally:
        db.close()


@router.get("/identities")
def list_identities(q: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    db = repo.get_session()
    try:
        if q:
            # Search path: counts are still per-row here (search is a
            # filtered query; the plain list below is the hot path
            # and is now a single GROUP BY).
            rows = repo.search_identities(db, q, limit, offset)
            pairs = [(r, repo.count_identity_sessions(db, r.id)) for r in rows]
        else:
            pairs = repo.list_identities_with_counts(db, limit, offset)
        return {
            "identities": [identity_to_dict(r, c) for r, c in pairs],
            "limit": limit,
            "offset": offset,
        }
    finally:
        db.close()


@router.get("/identities/lookup")
def lookup_identity(identifier: str) -> dict:
    """Returning-visitor lookup: try the identifier as employee id,
    login name, email, then phone, in that order."""
    from app.services.identity_service import find_identity

    db = repo.get_session()
    try:
        for fields in (
            identity_fields(employee_id=identifier),
            identity_fields(login_name=identifier),
            identity_fields(email=identifier),
            identity_fields(phone=identifier),
        ):
            row = find_identity(db, fields)
            if row:
                return identity_to_dict(row, repo.count_identity_sessions(db, row.id))
        raise HTTPException(status_code=404, detail="No identity found for that identifier")
    finally:
        db.close()


@router.get("/identities/{identity_id}")
def get_identity(identity_id: str) -> dict:
    db = repo.get_session()
    try:
        row = db.query(repo.Identity).filter_by(id=identity_id).first()
        if not row:
            raise HTTPException(status_code=404, detail="Identity not found")
        sessions = repo.identity_sessions_with_counts(db, identity_id)
        return {
            **identity_to_dict(row, len(sessions)),
            "sessions": [
                {
                    "id": s.id,
                    "title": s.title,
                    "updated_at": s.updated_at,
                    "messages": c,
                }
                for s, c in sessions
            ],
        }
    finally:
        db.close()
