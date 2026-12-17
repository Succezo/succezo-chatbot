"""API integration tests with the mocked LLM (no model file needed)."""

import time


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_session_and_chat_mocked(client):
    s = client.post("/api/v1/sessions", json={"title": "T"}).json()
    r = client.post(
        "/api/v1/chat",
        json={
            "session_id": s["id"],
            "message": "Hello",
            "collections": ["default"],
            "mode": "chat",
        },
    )
    assert r.status_code == 200
    assert "Mock answer" in r.json()["answer"]


def test_strict_mode_refuses_without_evidence(client):
    s = client.post("/api/v1/sessions", json={}).json()
    r = client.post(
        "/api/v1/chat",
        json={
            "session_id": s["id"],
            "message": "obscure question xyz",
            "collections": ["default"],
            "mode": "rag_strict",
        },
    )
    assert r.json()["answer"] == "not found in knowledge base"


def test_ingest_csv_then_grounded_chat(client):
    csv_text = "name,category,price\nAcme Widget,hardware,19.99\n"
    import base64

    r = client.post(
        "/api/v1/ingest/data",
        json={
            "collection": "default",
            "filename": "sample.csv",
            "content_base64": base64.b64encode(csv_text.encode()).decode(),
        },
    )
    assert r.status_code == 200
    job_id = r.json()["job_id"]
    for _ in range(50):
        job = client.get(f"/api/v1/ingest/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "done", job
    s = client.post("/api/v1/sessions", json={}).json()
    r = client.post(
        "/api/v1/chat",
        json={
            "session_id": s["id"],
            "message": "Acme Widget price",
            "collections": ["default"],
            "mode": "rag",
        },
    )
    assert r.status_code == 200
    assert r.json()["citations"], "grounded answer must carry citations"


def test_settings_take_effect_without_restart(client):
    r = client.put("/api/v1/settings", json={"temperature": 0.2})
    assert r.status_code == 200
    assert r.json()["overrides"]["temperature"] == 0.2


def test_session_export(client):
    s = client.post("/api/v1/sessions", json={}).json()
    client.post("/api/v1/chat", json={"session_id": s["id"], "message": "hi", "mode": "chat"})
    r = client.get(f"/api/v1/sessions/{s['id']}/export?format=md")
    assert r.status_code == 200
    assert "hi" in r.text
