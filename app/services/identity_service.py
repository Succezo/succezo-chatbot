"""Visitor / employee identity capture and stacking (v1.7).

Rules, in the user's own terms:
- If a login name is supplied, that *is* the identity — no name,
  phone or email is asked for.
- Otherwise, in customer mode, capture name + phone + email.
- In company (employee) mode, capture employee_id *instead of*
  name/phone/email.
- A returning person must not get a second identity row: resolve by
  any identifier they supply (employee_id, then login name, then
  email, then phone), fill in details that were missing before, and
  link their new session to the existing row. Sessions therefore
  "stack" under one identity, retrievable in full later.

Normalisation (so "John@Example.com", "+91 99999 99999" and
"  emp-42 " match their earlier visits): email lowercased, phone
reduced to digits, employee_id uppercased, login name lowercased
for matching (original casing kept in display_name where sensible).
Phone/email are stored in normalised form only — that is what makes
matching reliable, and it is documented, not hidden.
"""

from __future__ import annotations

import re
import time

from sqlalchemy.orm import Session

from app.db.models import Identity


def normalize_email(v: str | None) -> str:
    return (v or "").strip().lower()


def normalize_phone(v: str | None) -> str:
    return re.sub(r"\D", "", v or "")


def normalize_employee(v: str | None) -> str:
    return (v or "").strip().upper()


def normalize_login(v: str | None) -> str:
    return (v or "").strip().lower()


def normalize_name(v: str | None) -> str:
    return " ".join((v or "").split())


def identity_fields(
    login_name: str | None = None,
    customer_name: str | None = None,
    phone: str | None = None,
    email: str | None = None,
    employee_id: str | None = None,
) -> dict:
    return {
        "login_name": normalize_login(login_name),
        "customer_name": normalize_name(customer_name),
        "phone": normalize_phone(phone),
        "email": normalize_email(email),
        "employee_id": normalize_employee(employee_id),
    }


def has_any_identifier(fields: dict) -> bool:
    return any(fields.values())


def identity_key(fields: dict) -> str:
    if fields["employee_id"]:
        return f"employee:{fields['employee_id']}"
    if fields["login_name"]:
        return f"login:{fields['login_name']}"
    if fields["email"]:
        return f"email:{fields['email']}"
    if fields["phone"]:
        return f"phone:{fields['phone']}"
    return f"name:{fields['customer_name'].lower()}"


def identity_kind(fields: dict) -> str:
    if fields["employee_id"]:
        return "employee"
    if fields["login_name"] and not fields["customer_name"]:
        return "login"
    return "customer"


def display_name_for(fields: dict) -> str:
    if fields["employee_id"]:
        return fields["employee_id"]
    if fields["login_name"]:
        return fields["login_name"]
    if fields["customer_name"]:
        return fields["customer_name"]
    return fields["email"] or fields["phone"]


def find_identity(db: Session, fields: dict) -> Identity | None:
    """Match by any strong identifier, in priority order. Name alone
    only matches a row that itself has no email/phone/employee id,
    so two different customers sharing a common name are not merged."""
    if fields["employee_id"]:
        row = db.query(Identity).filter_by(employee_id=fields["employee_id"]).first()
        if row:
            return row
    if fields["login_name"]:
        row = db.query(Identity).filter_by(login_name=fields["login_name"]).first()
        if row:
            return row
    if fields["email"]:
        row = db.query(Identity).filter_by(email=fields["email"]).first()
        if row:
            return row
    if fields["phone"]:
        row = db.query(Identity).filter_by(phone=fields["phone"]).first()
        if row:
            return row
    if fields["customer_name"] and not (fields["email"] or fields["phone"]):
        row = (
            db.query(Identity)
            .filter_by(customer_name=fields["customer_name"], email="", phone="")
            .first()
        )
        if row:
            return row
    return None


def resolve_identity(db: Session, fields: dict) -> tuple[Identity, bool]:
    """Return (identity, created). Fills gaps in an existing row with
    newly supplied details; never overwrites a stored value with an
    empty one."""
    existing = find_identity(db, fields)
    if existing:
        changed = False
        for key in ("login_name", "customer_name", "phone", "email", "employee_id"):
            if fields[key] and not getattr(existing, key):
                setattr(existing, key, fields[key])
                changed = True
        if changed or not existing.display_name:
            if not existing.display_name:
                existing.display_name = display_name_for(fields)
            existing.updated_at = time.time()
        db.commit()
        db.refresh(existing)
        return existing, False
    row = Identity(
        key=identity_key(fields),
        kind=identity_kind(fields),
        display_name=display_name_for(fields),
        **fields,
    )
    db.add(row)
    try:
        db.commit()
    except Exception as e:
        # v1.7 audit P1: concurrent resolves for the same person
        # could both miss, then the loser hit a unique-constraint
        # 500 (and a poisoned session). Roll back, re-read the
        # winner's row, and fill its gaps instead of failing.
        from sqlalchemy.exc import IntegrityError

        db.rollback()
        if not isinstance(e, IntegrityError):
            raise
        winner = find_identity(db, fields)
        if winner is None:
            raise
        return _fill_identity(db, winner, fields), False
    db.refresh(row)
    return row, True


def _fill_identity(db: Session, existing: Identity, fields: dict) -> Identity:
    """Fill gaps on an existing row; used by the race-retry path."""
    changed = False
    for key in ("login_name", "customer_name", "phone", "email", "employee_id"):
        if fields[key] and not getattr(existing, key):
            setattr(existing, key, fields[key])
            changed = True
    if changed or not existing.display_name:
        if not existing.display_name:
            existing.display_name = display_name_for(fields)
        existing.updated_at = time.time()
    db.commit()
    db.refresh(existing)
    return existing


def resolve_payload_identity(db: Session, payload) -> str | None:
    """Resolve identity_id or identity fields on a request payload to
    an identity id, or None for an anonymous request. Raises
    LookupError if an explicit identity_id does not exist, so a
    caller never silently chats as "anonymous" when it asked for a
    tracked identity."""
    if getattr(payload, "identity_id", None):
        row = db.query(Identity).filter_by(id=payload.identity_id).first()
        if not row:
            raise LookupError(f"identity not found: {payload.identity_id}")
        return row.id
    fields = identity_fields(
        login_name=getattr(payload, "login_name", None),
        customer_name=getattr(payload, "customer_name", None),
        phone=getattr(payload, "phone", None),
        email=getattr(payload, "email", None),
        employee_id=getattr(payload, "employee_id", None),
    )
    if not has_any_identifier(fields):
        return None
    row, _created = resolve_identity(db, fields)
    return row.id


def identity_to_dict(row: Identity, session_count: int = 0) -> dict:
    return {
        "id": row.id,
        "key": row.key,
        "kind": row.kind,
        "display_name": row.display_name,
        "login_name": row.login_name,
        "customer_name": row.customer_name,
        "phone": row.phone,
        "email": row.email,
        "employee_id": row.employee_id,
        "session_count": session_count,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
