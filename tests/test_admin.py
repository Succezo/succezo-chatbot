"""Admin features: feedback, search, templates, analytics, chunks, config export."""

import base64
import time


def test_feedback_and_analytics(client):
    s = client.post("/api/v1/sessions", json={}).json()
    client.post("/api/v1/chat", json={"session_id": s["id"], "message": "hi", "mode": "chat"})
    r = client.post(
        "/api/v1/feedback", json={"session_id": s["id"], "rating": 5, "comment": "good"}
    )
    assert r.status_code == 200
    analytics = client.get("/api/v1/admin/analytics").json()
    assert analytics["sessions"] >= 1
    assert analytics["feedback_count"] >= 1
    assert analytics["feedback_avg_rating"] == 5.0
    found = client.get("/api/v1/sessions/search?q=hi").json()
    assert any(sess["id"] == s["id"] for sess in found["sessions"])


def test_prompt_templates(client):
    r = client.post(
        "/api/v1/prompt-templates",
        json={"name": "summarise", "template": "Summarise {{topic}} in {{language}}."},
    )
    assert r.status_code == 200
    assert r.json()["variables"] == ["language", "topic"]
    lst = client.get("/api/v1/prompt-templates").json()["templates"]
    assert any(t["name"] == "summarise" for t in lst)


def test_chunks_and_config_export(client):
    csv_text = "name,category,price\nAcme Widget,hardware,19.99\n"
    job = client.post(
        "/api/v1/ingest/data",
        json={
            "collection": "default",
            "filename": "sample.csv",
            "content_base64": base64.b64encode(csv_text.encode()).decode(),
        },
    ).json()
    for _ in range(50):
        status = client.get(f"/api/v1/ingest/jobs/{job['job_id']}").json()
        if status["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert status["status"] == "done"
    chunks = client.get("/api/v1/collections/default/chunks").json()
    assert chunks["total"] >= 1
    assert "Acme Widget" in chunks["chunks"][0]["text"]
    export = client.get("/api/v1/admin/config/export").json()
    assert "overrides" in export


def test_analytical_query_wired(client):
    csv_text = "name,price\nA,10\nB,20\nC,30\n"
    job = client.post(
        "/api/v1/ingest/data",
        json={
            "collection": "default",
            "filename": "prices.csv",
            "content_base64": base64.b64encode(csv_text.encode()).decode(),
        },
    ).json()
    for _ in range(50):
        status = client.get(f"/api/v1/ingest/jobs/{job['job_id']}").json()
        if status["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    s = client.post("/api/v1/sessions", json={}).json()
    r = client.post(
        "/api/v1/chat",
        json={
            "session_id": s["id"],
            "message": "What is the total price?",
            "collections": ["default"],
            "mode": "rag",
        },
    )
    assert r.json()["backend"] == "analytical"
    assert "60" in r.json()["answer"]
