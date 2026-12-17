"""WhatsApp no-answer routing: mapping lookup, message build, providers.

Providers (all real, none faked):
- ``manual`` (default): no API call. Returns a ``wa.me`` link with the
  message prefilled. Status is ``pending_manual`` — never ``sent``.
- ``meta``: WhatsApp Business Cloud API. Requires, in settings:
  ``whatsapp_token``, ``whatsapp_phone_id``. Sends via Graph API.
  Any HTTP error -> status ``failed`` with the provider error stored.
- ``twilio``: Twilio WhatsApp API. Requires ``whatsapp_twilio_sid``,
  ``whatsapp_twilio_token``, ``whatsapp_twilio_from`` (whatsapp:+...).

Mapping lookup: exact trigger + collection first, then trigger + '*',
then trigger 'all_no_answer' + collection, then 'all_no_answer' + '*'.
Only enabled mappings match. If no mapping matches and routing is
enabled, a built-in manual fallback (admin number from settings, or
empty number -> wa.me link without a number, user picks the contact)
is used. If routing is disabled, no escalation is created at all.
"""

from __future__ import annotations

import urllib.parse

from app.db.models import Escalation, WhatsAppMapping


def build_message(template: str, question: str, session_id: str) -> str:
    return (
        template.replace("{question}", question)
        .replace("{session_id}", session_id)
        .replace("{session}", session_id)
    )


DEFAULT_LINK_QUERY_CHARS = 120


def shorten_query(question: str, max_chars: int = DEFAULT_LINK_QUERY_CHARS) -> str:
    """Shorten a question for the wa.me link text.

    The stored escalation message (and any Meta/Twilio send) keeps the
    full question so the human agent has full context; only the link
    that the user taps is kept short, otherwise a long question makes
    an unwieldy wa.me URL. Truncation prefers a word boundary.
    """
    q = " ".join((question or "").split())
    if max_chars < 20:
        max_chars = 20
    if len(q) <= max_chars:
        return q
    cut = q[:max_chars].rsplit(" ", 1)[0] or q[:max_chars]
    return cut + "…"


def _link_query_chars(settings: dict) -> int:
    try:
        n = int(settings.get("whatsapp_link_query_chars", DEFAULT_LINK_QUERY_CHARS))
    except (TypeError, ValueError):
        return DEFAULT_LINK_QUERY_CHARS
    return max(20, min(500, n))


def wa_link(phone_number: str, message: str) -> str:
    number = "".join(c for c in phone_number if c.isdigit() or c == "+").lstrip("+")
    q = urllib.parse.quote(message)
    return f"https://wa.me/{number}?text={q}" if number else f"https://wa.me/?text={q}"


def find_mapping(db, trigger: str, collection: str) -> WhatsAppMapping | None:
    rows = db.query(WhatsAppMapping).filter_by(enabled=1).all()
    for trig, coll in (
        (trigger, collection),
        (trigger, "*"),
        ("all_no_answer", collection),
        ("all_no_answer", "*"),
    ):
        for r in rows:
            if r.trigger == trig and r.collection == coll:
                return r
    return None


def create_escalation(
    db, session_id: str, question: str, reason: str, collections: list[str], settings: dict
) -> dict | None:
    """Create an escalation if routing is enabled. Returns a dict for
    the chat response, or None when routing is disabled."""
    if not settings.get("whatsapp_routing_enabled", False):
        return None
    collection = collections[0] if collections else "*"
    mapping = find_mapping(db, reason, collection)
    if mapping:
        phone, provider = mapping.phone_number, mapping.provider
        template = mapping.template
    else:
        phone = str(settings.get("whatsapp_admin_number", "") or "")
        provider = str(settings.get("whatsapp_provider", "manual") or "manual")
        template = str(
            settings.get(
                "whatsapp_template",
                "Hi, I asked: {question} — it could not answer. (session {session_id})",
            )
        )
    message = build_message(template, question, session_id)
    # The wa.me link carries a SHORT version of the query; the stored
    # message (and any Meta/Twilio send) keeps the full question.
    link_message = build_message(
        template, shorten_query(question, _link_query_chars(settings)), session_id
    )
    esc = Escalation(
        session_id=session_id,
        question=question,
        reason=reason,
        phone_number=phone,
        provider=provider,
        wa_link=wa_link(phone, link_message),
        message=message,
        status="pending_manual",
    )
    db.add(esc)
    db.commit()
    db.refresh(esc)
    return {
        "id": esc.id,
        "phone_number": phone,
        "provider": provider,
        "wa_link": esc.wa_link,
        "link_message": link_message,
        "message": message,
        "status": esc.status,
    }


def send_escalation(db, escalation: Escalation, settings: dict) -> dict:
    """Attempt a real provider send. Manual provider never 'sends' —
    it returns the wa.me link and keeps status pending_manual.

    Idempotency (P1): an already-sent escalation is never re-sent.
    A duplicate click / retry after a successful send used to call the
    provider again, potentially double-messaging the recipient. Failed
    escalations remain retryable."""
    if escalation.status == "sent":
        return {
            "status": "already_sent",
            "wa_link": escalation.wa_link,
            "detail": "Escalation was already sent; provider not called again.",
        }
    if not escalation.phone_number:
        escalation.status = "failed"
        escalation.provider_response = "No phone number on escalation."
        db.commit()
        return {"status": "failed", "detail": escalation.provider_response}
    if escalation.provider == "manual":
        return {
            "status": escalation.status,
            "wa_link": escalation.wa_link,
            "detail": "Manual route: share the wa.me link with the user; no API send attempted.",
        }
    if escalation.provider == "meta":
        return _send_meta(db, escalation, settings)
    if escalation.provider == "twilio":
        return _send_twilio(db, escalation, settings)
    escalation.status = "failed"
    escalation.provider_response = f"Unknown provider: {escalation.provider}"
    db.commit()
    return {"status": "failed", "detail": escalation.provider_response}


def _send_meta(db, escalation: Escalation, settings: dict) -> dict:
    import httpx

    token = settings.get("whatsapp_token", "")
    phone_id = settings.get("whatsapp_phone_id", "")
    if not token or not phone_id:
        escalation.status = "failed"
        escalation.provider_response = (
            "Meta provider not configured: whatsapp_token / whatsapp_phone_id missing."
        )
        db.commit()
        return {"status": "failed", "detail": escalation.provider_response}
    to = "".join(c for c in escalation.phone_number if c.isdigit())
    try:
        r = httpx.post(
            f"https://graph.facebook.com/v21.0/{phone_id}/messages",
            json={
                "messaging_product": "whatsapp",
                "to": to,
                "type": "text",
                "text": {"body": escalation.message},
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Meta API {r.status_code}: {r.text[:300]}")
        escalation.status = "sent"
        escalation.provider_response = r.text[:500]
    except Exception as e:
        escalation.status = "failed"
        escalation.provider_response = str(e)[:500]
    db.commit()
    return {"status": escalation.status, "detail": escalation.provider_response}


def _send_twilio(db, escalation: Escalation, settings: dict) -> dict:
    import httpx

    sid = settings.get("whatsapp_twilio_sid", "")
    token = settings.get("whatsapp_twilio_token", "")
    from_num = settings.get("whatsapp_twilio_from", "")
    if not sid or not token or not from_num:
        escalation.status = "failed"
        escalation.provider_response = "Twilio provider not configured: sid/token/from missing."
        db.commit()
        return {"status": "failed", "detail": escalation.provider_response}
    to = (
        escalation.phone_number
        if escalation.phone_number.startswith("whatsapp:")
        else f"whatsapp:+{''.join(c for c in escalation.phone_number if c.isdigit())}"
    )
    try:
        r = httpx.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            data={"From": from_num, "To": to, "Body": escalation.message},
            auth=(sid, token),
            timeout=30,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Twilio API {r.status_code}: {r.text[:300]}")
        escalation.status = "sent"
        escalation.provider_response = r.text[:500]
    except Exception as e:
        escalation.status = "failed"
        escalation.provider_response = str(e)[:500]
    db.commit()
    return {"status": escalation.status, "detail": escalation.provider_response}
