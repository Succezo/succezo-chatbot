"""Embeddable widget: public opt-in chat, JS serving, demo page.

The widget endpoint is disabled by default and must stay that way;
when enabled it answers only in grounded rag mode and ignores any
client-supplied configuration overrides.
"""

import time


def test_widget_disabled_by_default(client):
    r = client.post(
        "/api/v1/widget/chat",
        json={"message": "hello", "collections": ["default"]},
    )
    assert r.status_code == 403
    assert "WIDGET_PUBLIC_CHAT_ENABLED" in r.json()["detail"]


def test_widget_js_and_demo_served(client):
    js = client.get("/api/v1/widget.js")
    assert js.status_code == 200
    assert "llama-widget" in js.text
    assert "widget/chat" in js.text
    demo = client.get("/api/v1/widget/demo")
    assert demo.status_code == 200
    assert "widget.js" in demo.text


def _enable_widget(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("WIDGET_PUBLIC_CHAT_ENABLED", "1")
    get_settings.cache_clear()
    # The fixture's teardown clears the cache again, so no leak.
    return get_settings()


def test_widget_chat_enabled_grounded(client, monkeypatch):
    _enable_widget(client, monkeypatch)
    # Ingest one row first so the answer is grounded with a citation.
    r = client.post(
        "/api/v1/ingest/data",
        json={
            "collection": "default",
            "filename": "items.csv",
            "content_text": "item,price\nwidget,42\n",
            "text_columns": ["item"],
            "metadata_columns": ["price"],
        },
    )
    job_id = r.json()["job_id"]
    for _ in range(50):
        job = client.get(f"/api/v1/ingest/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "done", job
    chat = client.post(
        "/api/v1/widget/chat",
        json={"message": "What is the price of widget?", "collections": ["default"]},
    )
    assert chat.status_code == 200, chat.text
    body = chat.json()
    assert body["mode"] == "rag"
    assert body["session_id"]
    assert any(c["source"] == "items.csv" for c in body["citations"])
    # No debug payload leaks through the public endpoint.
    assert "debug" not in body
    # A second question on the returned session continues the chat.
    chat2 = client.post(
        "/api/v1/widget/chat",
        json={
            "message": "What is the price of widget?",
            "collections": ["default"],
            "session_id": body["session_id"],
        },
    )
    assert chat2.json()["session_id"] == body["session_id"]


def test_widget_chat_rejects_bad_collection(client, monkeypatch):
    _enable_widget(client, monkeypatch)
    r = client.post(
        "/api/v1/widget/chat",
        json={"message": "hi", "collections": ["../etc"]},
    )
    assert r.status_code in (422, 400)
