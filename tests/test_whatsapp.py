"""WhatsApp routing: mapping CRUD, strict no-answer escalation, manual send honesty."""


def test_mapping_crud(client):
    r = client.post(
        "/api/v1/whatsapp/mappings",
        json={
            "trigger": "no_evidence",
            "collection": "*",
            "phone_number": "919999999999",
            "provider": "manual",
            "template": "Help with {question} (session {session_id})",
        },
    )
    assert r.status_code == 200
    mapping_id = r.json()["id"]
    lst = client.get("/api/v1/whatsapp/mappings").json()["mappings"]
    assert any(m["id"] == mapping_id for m in lst)
    assert client.delete(f"/api/v1/whatsapp/mappings/{mapping_id}").json()["deleted"] is True
    # Invalid provider / trigger are rejected, not silently stored.
    assert (
        client.post(
            "/api/v1/whatsapp/mappings",
            json={"trigger": "no_evidence", "phone_number": "1", "provider": "smoke_signal"},
        ).status_code
        == 400
    )


def test_strict_no_answer_creates_whatsapp_escalation(client):
    client.put(
        "/api/v1/settings",
        json={
            "whatsapp_routing_enabled": True,
            "whatsapp_admin_number": "919999999999",
            "whatsapp_provider": "manual",
        },
    )
    s = client.post("/api/v1/sessions", json={}).json()
    r = client.post(
        "/api/v1/chat",
        json={
            "session_id": s["id"],
            "message": "obscure xyz question",
            "collections": ["default"],
            "mode": "rag_strict",
        },
    )
    esc = r.json()["whatsapp_escalation"]
    assert esc is not None, "strict no-answer must escalate when routing is enabled"
    assert esc["status"] == "pending_manual", "manual route must never claim 'sent'"
    assert esc["wa_link"].startswith("https://wa.me/919999999999?text=")
    assert "obscure xyz question" in esc["message"]
    # Escalation appears in the admin queue.
    queue = client.get("/api/v1/whatsapp/escalations").json()["escalations"]
    assert any(e["id"] == esc["id"] for e in queue)
    # Manual send does not fake delivery.
    sent = client.post(f"/api/v1/whatsapp/escalations/{esc['id']}/send").json()
    assert sent["status"] == "pending_manual"


def test_wa_link_carries_short_query_not_full_question(client):
    import urllib.parse

    client.put(
        "/api/v1/settings",
        json={
            "whatsapp_routing_enabled": True,
            "whatsapp_admin_number": "919999999999",
            "whatsapp_provider": "manual",
            "whatsapp_link_query_chars": 40,
        },
    )
    long_q = " ".join(["obscure"] * 30) + " xyz tail that must not appear in the link"
    s = client.post("/api/v1/sessions", json={}).json()
    r = client.post(
        "/api/v1/chat",
        json={
            "session_id": s["id"],
            "message": long_q,
            "collections": ["default"],
            "mode": "rag_strict",
        },
    )
    esc = r.json()["whatsapp_escalation"]
    assert esc is not None
    link_text = urllib.parse.unquote(
        urllib.parse.urlparse(esc["wa_link"]).query.split("text=", 1)[1]
    )
    assert "obscure" in link_text
    assert "xyz tail that must not appear in the link" not in link_text
    assert len(link_text) < len(long_q)
    # Full question is still stored for the human agent / Meta/Twilio send.
    assert long_q in esc["message"]


def test_no_escalation_when_routing_disabled(client):
    s = client.post("/api/v1/sessions", json={}).json()
    r = client.post(
        "/api/v1/chat",
        json={
            "session_id": s["id"],
            "message": "obscure xyz question",
            "collections": ["default"],
            "mode": "rag_strict",
        },
    )
    assert r.json()["whatsapp_escalation"] is None


def test_settings_mask_secrets(client):
    client.put("/api/v1/settings", json={"whatsapp_token": "secret-token-123"})
    overrides = client.get("/api/v1/settings").json()["overrides"]
    assert overrides["whatsapp_token"] == "***set***"
    assert "secret-token-123" not in str(overrides)
    # A masked placeholder must not overwrite the real secret.
    client.put("/api/v1/settings", json={"whatsapp_token": "***set***"})
    overrides2 = client.get("/api/v1/settings").json()["overrides"]
    assert overrides2["whatsapp_token"] == "***set***"
