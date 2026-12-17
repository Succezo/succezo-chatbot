"""Production-audit regression tests (v1.2).

Each test names the defect it guards, so a future regression shows up
as a named audit failure, not a mystery.
"""

import pytest

from app.core.config import get_settings
from app.core.security import RATE_LIMITER, validate_magic_header
from app.db import repo
from app.db.models import Escalation


def test_metrics_and_logs_require_api_key(client, monkeypatch):
    # v1.1: /metrics and /logs were public even with API_KEY set.
    monkeypatch.setenv("API_KEY", "secret123")
    get_settings.cache_clear()
    try:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/metrics").status_code == 401
        assert client.get("/api/v1/logs").status_code == 401
        assert client.get("/api/v1/metrics", headers={"X-API-Key": "secret123"}).status_code == 200
    finally:
        monkeypatch.setenv("API_KEY", "")
        get_settings.cache_clear()


def test_security_headers_present(client):
    r = client.get("/api/v1/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]


def test_ready_endpoint(client):
    assert client.get("/ready").json()["status"] == "ready"


def test_settings_validation_rejects_bad_values(client):
    assert client.put("/api/v1/settings", json={"temperature": 99}).status_code == 400
    assert client.put("/api/v1/settings", json={"mode": "bogus"}).status_code == 400
    assert client.put("/api/v1/settings", json={"temperature": "hot"}).status_code == 400


def test_settings_unknown_key_is_flagged_not_silent(client):
    r = client.put("/api/v1/settings", json={"temprature": 0.5})
    assert r.status_code == 200
    assert "temprature" in r.json()["unknown_keys"]


def test_chat_rejects_blank_message_and_bad_mode_and_bad_collection(client):
    assert client.post("/api/v1/chat", json={"message": "   "}).status_code == 422
    assert client.post("/api/v1/chat", json={"message": "hi", "mode": "bogus"}).status_code == 422
    assert (
        client.post("/api/v1/chat", json={"message": "hi", "collections": ["../x"]}).status_code
        == 422
    )


def test_chat_records_atomic_turn(client):
    s = client.post("/api/v1/sessions", json={}).json()
    r = client.post("/api/v1/chat", json={"session_id": s["id"], "message": "hi", "mode": "chat"})
    assert r.status_code == 200
    history = client.get(f"/api/v1/sessions/{s['id']}").json()
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]


def test_job_state_machine(client):
    db = repo.get_session()
    try:
        job = repo.create_job(db, "documents")
        with pytest.raises(ValueError):
            repo.update_job(db, job.id, "done")
        repo.update_job(db, job.id, "running")
        repo.update_job(db, job.id, "done")
        with pytest.raises(ValueError):
            repo.update_job(db, job.id, "running")
    finally:
        db.close()


def test_whatsapp_already_sent_is_not_resent(client):
    db = repo.get_session()
    try:
        row = Escalation(
            session_id="s",
            question="q?",
            phone_number="919999999999",
            provider="manual",
            wa_link="https://wa.me/919999999999",
            status="sent",
        )
        db.add(row)
        db.commit()
        esc_id = row.id
    finally:
        db.close()
    r = client.post(f"/api/v1/whatsapp/escalations/{esc_id}/send")
    assert r.status_code == 200
    assert r.json()["status"] == "already_sent"


def test_model_path_traversal_rejected(tmp_path):
    from app.core.errors import ModelNotLoadedError
    from app.llm.runner import LlamaRunner

    runner = LlamaRunner(models_dir=str(tmp_path), backend="llama_cpp")
    with pytest.raises(ModelNotLoadedError):
        runner.load("../evil.gguf")
    with pytest.raises(ModelNotLoadedError):
        runner.load("/etc/passwd")


def test_magic_header_validation():
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        validate_magic_header(b"not a pdf", ".pdf")
    validate_magic_header(b"%PDF-1.4 fake", ".pdf")
    with pytest.raises(HTTPException):
        validate_magic_header(b"not a zip", ".docx")


def test_rate_limit_returns_429(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "2")
    get_settings.cache_clear()
    RATE_LIMITER.reset()
    try:
        for _ in range(2):
            assert (
                client.post("/api/v1/chat", json={"message": "hi", "mode": "chat"}).status_code
                == 200
            )
        r = client.post("/api/v1/chat", json={"message": "hi", "mode": "chat"})
        assert r.status_code == 429
        assert r.headers.get("Retry-After") == "60"
    finally:
        monkeypatch.setenv("RATE_LIMIT_PER_MIN", "1000")
        get_settings.cache_clear()
        RATE_LIMITER.reset()


def test_sessions_pagination_and_audit_log(client):
    for _ in range(3):
        client.post("/api/v1/sessions", json={})
    r = client.get("/api/v1/sessions?limit=2")
    assert len(r.json()["sessions"]) == 2
    sid = client.post("/api/v1/sessions", json={}).json()["id"]
    client.delete(f"/api/v1/sessions/{sid}")
    audit = client.get("/api/v1/admin/audit").json()
    assert any(a["action"] == "session.delete" for a in audit["audit"])


def test_config_validation():
    from app.core.config import Settings

    s = Settings(llm_backend="bogus")
    with pytest.raises(ValueError):
        s.validate_config()
    s2 = Settings(max_upload_mb=0)
    with pytest.raises(ValueError):
        s2.validate_config()


def test_ingest_chunk_params_validated(client):
    r = client.post(
        "/api/v1/ingest/documents",
        data={"collection": "default", "strategy": "bogus"},
        files={"files": ("a.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 400
    r = client.post(
        "/api/v1/ingest/documents",
        data={"collection": "default", "chunk_size": 10},
        files={"files": ("a.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 400


def test_model_download_params_validated(client):
    r = client.post("/api/v1/models/download?repo_id=bad&filename=x.gguf")
    assert r.status_code == 400
    r = client.post("/api/v1/models/download?repo_id=owner/model&filename=../x.gguf")
    assert r.status_code == 400


# --- v1.7 production audit: SQL pagination + security headers -------
def _ingest_csv(client, filename, text):
    import time as _time

    r = client.post(
        "/api/v1/ingest/data",
        json={
            "collection": "default",
            "filename": filename,
            "content_text": text,
            "text_columns": ["item"],
            "metadata_columns": ["price"],
        },
    )
    job_id = r.json()["job_id"]
    for _ in range(50):
        job = client.get(f"/api/v1/ingest/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            break
        _time.sleep(0.1)
    assert job["status"] == "done", job


def test_documents_pagination_sql_and_collection_counts(client):
    for i in range(3):
        _ingest_csv(client, f"items{i}.csv", f"item,price\nthing{i},1{i}\n")
    page1 = client.get("/api/v1/collections/default/documents?limit=2&offset=0").json()
    page2 = client.get("/api/v1/collections/default/documents?limit=2&offset=2").json()
    assert len(page1["documents"]) == 2
    assert len(page2["documents"]) == 1
    names = {d["filename"] for d in page1["documents"]} | {
        d["filename"] for d in page2["documents"]
    }
    assert names == {"items0.csv", "items1.csv", "items2.csv"}
    cols = client.get("/api/v1/collections").json()["collections"]
    default = [c for c in cols if c["name"] == "default"][0]
    assert default["documents"] == 3


def test_security_headers_on_api_and_error_responses(client):
    ok = client.get("/api/v1/health")
    assert ok.headers["X-Content-Type-Options"] == "nosniff"
    assert ok.headers["X-Frame-Options"] == "DENY"
    assert ok.headers["Referrer-Policy"] == "no-referrer"
    assert ok.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    err = client.get("/api/v1/sessions/does-not-exist")
    assert err.status_code == 404
    assert err.headers["X-Content-Type-Options"] == "nosniff"
    assert "Traceback" not in err.text and "sqlalchemy" not in err.text.lower()


def test_escalations_pagination_honoured(client):
    body = client.get("/api/v1/whatsapp/escalations?limit=10&offset=0").json()
    assert body["limit"] == 10 and body["escalations"] == []


# --- v1.7 audit (DB) regression tests ------------------------------------


def test_data_ingest_registers_document_row(client):
    """v1.7 audit P1: data ingest indexed chunks but created no
    Document row, so documents/counts/delete could not see it."""
    _ingest_csv(client, "data_doc.csv", "item,price\nthing,10\n")
    docs = client.get("/api/v1/collections/default/documents").json()["documents"]
    assert [d["filename"] for d in docs] == ["data_doc.csv"]
    doc_id = docs[0]["id"]
    r = client.delete(f"/api/v1/collections/default/documents/{doc_id}")
    assert r.status_code == 200
    assert client.get("/api/v1/collections/default/documents").json()["documents"] == []


def test_identity_phone_uniqueness_and_session_counts_single_query(client):
    """v1.7 audit P1: phone-first and email-first visits for the same
    person must not create two identities; list counts must come
    from one GROUP BY, not per-row COUNTs."""
    from app.services.identity_service import identity_fields, resolve_identity

    db = repo.get_session()
    try:
        row1, created1 = resolve_identity(db, identity_fields(phone="5551234"))
        row2, created2 = resolve_identity(
            db, identity_fields(email="a@example.com", phone="5551234")
        )
        assert created1 and not created2 and row1.id == row2.id
        assert row2.email == "a@example.com"
        pairs = repo.list_identities_with_counts(db)
        assert len(pairs) == 1 and pairs[0][1] == 0
    finally:
        db.close()


def test_session_delete_clears_feedback_and_escalation(client):
    """v1.7 audit P1: Feedback/Escalation session_id are plain
    strings, so session delete used to orphan them (and analytics
    kept counting them)."""
    from app.db.models import Escalation, Feedback

    db = repo.get_session()
    try:
        s = repo.create_session(db, "t")
        db.add(Feedback(session_id=s.id, rating=5))
        db.add(Escalation(session_id=s.id, question="q", reason="no-answer"))
        db.commit()
        assert repo.delete_session(db, s.id) is True
        assert db.query(Feedback).filter_by(session_id=s.id).count() == 0
        assert db.query(Escalation).filter_by(session_id=s.id).count() == 0
    finally:
        db.close()


def test_jobs_list_and_stale_reaper(client):
    """v1.7 audit P1: stuck running jobs were invisible (no list)
    and unrecoverable (no reaper); a fresh running job must not
    be reaped by an old-age threshold."""
    import time as _time

    db = repo.get_session()
    try:
        stale = repo.create_job(db, "data")
        repo.update_job(db, stale.id, "running")
        stale.created_at = _time.time() - 25 * 3600
        db.commit()
        fresh = repo.create_job(db, "data")
        repo.update_job(db, fresh.id, "running")
        stale_id, fresh_id = stale.id, fresh.id
    finally:
        db.close()
    body = client.get("/api/v1/ingest/jobs?status=running").json()
    assert {j["id"] for j in body["jobs"]} == {stale_id, fresh_id}
    r = client.post("/api/v1/admin/maintenance/reap-jobs", json={"max_age_hours": 24})
    assert r.json()["reaped"] == 1
    assert client.get(f"/api/v1/ingest/jobs/{stale_id}").json()["status"] == "error"
    assert client.get(f"/api/v1/ingest/jobs/{fresh_id}").json()["status"] == "running"


def test_identity_search_pagination_offset(client):
    """v1.7 audit P1: identity search ignored offset, so search
    pagination was broken."""
    from app.services.identity_service import identity_fields, resolve_identity

    db = repo.get_session()
    try:
        for i in range(3):
            resolve_identity(db, identity_fields(customer_name=f"Searchy{i}", phone=f"900{i}"))
    finally:
        db.close()
    page1 = client.get("/api/v1/identities?q=Searchy&limit=2&offset=0").json()["identities"]
    page2 = client.get("/api/v1/identities?q=Searchy&limit=2&offset=2").json()["identities"]
    assert len(page1) == 2 and len(page2) == 1
    assert {i["id"] for i in page1}.isdisjoint({i["id"] for i in page2})


# --- v1.7 audit (security) regression tests ------------------------------


def test_backup_requires_main_key_not_readonly(client, monkeypatch):
    """v1.7 audit P1: read-only key could download the raw app.db
    backup (unmasked tokens + all identities/sessions), defeating
    masking on every other read path."""
    from app.core.config import get_settings

    monkeypatch.setenv("API_KEY", "main-key")
    monkeypatch.setenv("READONLY_API_KEY", "ro-key")
    get_settings.cache_clear()
    try:
        ro = client.get("/api/v1/admin/backup", headers={"X-API-Key": "ro-key"})
        assert ro.status_code == 403
        main = client.get("/api/v1/admin/backup", headers={"X-API-Key": "main-key"})
        assert main.status_code == 200
        assert main.headers["content-type"] == "application/zip"
    finally:
        get_settings.cache_clear()


def test_preset_apply_and_config_import_mask_secrets(client):
    """v1.7 audit P1: applying a preset or importing config
    previously returned raw settings, leaking pre-existing tokens."""
    client.put("/api/v1/settings", json={"whatsapp_token": "tok-secret-123"})
    r = client.post("/api/v1/presets/balanced/apply")
    assert r.status_code == 200
    assert r.json()["overrides"].get("whatsapp_token") == "***set***"
    r2 = client.post("/api/v1/admin/config/import", json={"overrides": {"tone": "brief"}})
    assert r2.status_code == 200
    assert r2.json()["overrides"].get("whatsapp_token") == "***set***"


def test_widget_honours_identity_required_and_widget_only_sessions(client):
    """v1.7 audit P2: widget chat ignored identity_required, and a
    caller-supplied session_id could pollute any session."""
    import os

    os.environ["WIDGET_PUBLIC_CHAT_ENABLED"] = "1"
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        client.put("/api/v1/settings", json={"identity_required": True})
        r = client.post(
            "/api/v1/widget/chat",
            json={"message": "hello", "collections": ["default"]},
        )
        assert r.status_code == 422
        # An operator session id must not be adopted by the widget.
        db = repo.get_session()
        try:
            s = repo.create_session(db, "Operator chat")
            op_id = s.id
        finally:
            db.close()
        client.put("/api/v1/settings", json={"identity_required": False})
        r2 = client.post(
            "/api/v1/widget/chat",
            json={"message": "hello", "collections": ["default"], "session_id": op_id},
        )
        assert r2.status_code == 200
        assert r2.json()["session_id"] != op_id
    finally:
        os.environ.pop("WIDGET_PUBLIC_CHAT_ENABLED", None)
        get_settings.cache_clear()


def test_data_ingest_rejects_bad_collection_name(client):
    """v1.7 audit P2: data ingest accepted any collection string
    while chat/URL ingest validated it."""
    r = client.post(
        "/api/v1/ingest/data",
        json={"collection": "bad name!", "filename": "x.csv", "content_text": "a\n1\n"},
    )
    assert r.status_code == 422
