"""Succezo brand + theme (v1.6): single source of truth, health
branding, theme settings validation, read-only key, session pruning."""

import time


def test_health_carries_succezo_brand(client):
    body = client.get("/api/v1/health").json()
    assert body["brand"] == "Succezo"
    assert body["product"] == "Succezo RAG Chatbot"
    assert body["version"] == "1.7.0"


def test_brand_module_is_single_source():
    from app.core.brand import ACCENTS, BRAND, DEFAULT_ACCENT, DEFAULT_THEME_MODE

    assert BRAND == "Succezo"
    assert DEFAULT_THEME_MODE == "dark"
    assert DEFAULT_ACCENT == "succezo_blend"
    assert set(ACCENTS) == {"succezo_blend", "navy", "peacock", "sunrise"}
    assert ACCENTS["succezo_blend"]["primary"] == "#0A1F44"  # navy
    assert ACCENTS["succezo_blend"]["secondary"] == "#0E7C7B"  # peacock
    assert ACCENTS["succezo_blend"]["accent"] == "#FF6B1A"  # sunrise


def test_theme_settings_validated(client):
    r = client.put(
        "/api/v1/settings",
        json={
            "theme_mode": "system",
            "accent": "sunrise",
            "density": "compact",
            "motion": "reduced",
        },
    )
    assert r.status_code == 200, r.text
    overrides = client.get("/api/v1/settings").json()["overrides"]
    assert overrides["theme_mode"] == "system"
    assert overrides["accent"] == "sunrise"
    assert overrides["density"] == "compact"
    assert overrides["motion"] == "reduced"
    # Invalid accent is rejected, not silently stored.
    bad = client.put("/api/v1/settings", json={"accent": "hotpink"})
    assert bad.status_code in (400, 422)


def test_frontend_theme_resolves_defaults_and_system():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "frontend"))
    from theme import ACCENTS, resolve_theme, theme_css

    assert resolve_theme({})["mode"] == "dark"  # Succezo default, not light
    assert resolve_theme({"theme": "light"})["mode"] == "light"  # legacy key
    assert resolve_theme({"theme_mode": "system"})["mode"] == "system"
    assert resolve_theme({"accent": "nope"})["accent"] == "succezo_blend"
    css = theme_css(resolve_theme({"theme_mode": "system"}))
    assert "prefers-color-scheme: dark" in css
    assert "#0A1F44" in css  # navy present in every accent blend
    assert ACCENTS["peacock"]["primary"] == "#0E7C7B"


def test_readonly_key_get_only(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("API_KEY", "main-key")
    monkeypatch.setenv("READONLY_API_KEY", "read-key")
    get_settings.cache_clear()
    try:
        ok = client.get("/api/v1/sessions", headers={"X-API-Key": "read-key"})
        assert ok.status_code == 200, ok.text
        denied = client.post(
            "/api/v1/chat",
            json={"message": "hi", "mode": "chat"},
            headers={"X-API-Key": "read-key"},
        )
        assert denied.status_code == 403
        main = client.post(
            "/api/v1/chat",
            json={"message": "hi", "mode": "chat"},
            headers={"X-API-Key": "main-key"},
        )
        assert main.status_code == 200, main.text
    finally:
        get_settings.cache_clear()


def test_prune_sessions(client):
    from app.db import repo
    from app.db.models import ChatSession

    created = client.post("/api/v1/sessions", json={"title": "Old chat"}).json()
    sid = created["id"]
    # Backdate the session, then prune with a 30-day window.
    db = repo.get_session()
    try:
        row = db.query(ChatSession).filter_by(id=sid).first()
        row.updated_at = time.time() - 100 * 86400
        db.commit()
    finally:
        db.close()
    pruned = client.post("/api/v1/admin/maintenance/prune-sessions", json={"days": 30})
    assert pruned.status_code == 200, pruned.text
    assert pruned.json()["pruned"] == 1
    assert client.get(f"/api/v1/sessions/{sid}").status_code in (404, 400)
    # Pruning again finds nothing — idempotent.
    assert (
        client.post("/api/v1/admin/maintenance/prune-sessions", json={"days": 30}).json()["pruned"]
        == 0
    )
