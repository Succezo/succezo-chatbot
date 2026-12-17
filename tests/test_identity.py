"""Identity capture + stacking (v1.7): login vs customer vs employee,
normalisation, one row per person, sessions stacked under it."""


def test_customer_identity_created_and_normalised(client):
    r = client.post(
        "/api/v1/identities",
        json={
            "customer_name": "  Priya  Sharma ",
            "phone": "+91 99999 99999",
            "email": "Priya@Example.com",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] is True
    assert body["kind"] == "customer"
    assert body["email"] == "priya@example.com"
    assert body["phone"] == "919999999999"
    assert body["customer_name"] == "Priya Sharma"
    assert body["key"] == "email:priya@example.com"


def test_returning_customer_stacks_not_duplicates(client):
    first = client.post(
        "/api/v1/identities",
        json={
            "customer_name": "Priya Sharma",
            "phone": "919999999999",
            "email": "priya@example.com",
        },
    ).json()
    # Second visit: same email, different phone formatting, no name.
    second = client.post(
        "/api/v1/identities", json={"email": "PRIYA@example.com", "phone": "+91-99999-99999"}
    ).json()
    assert second["created"] is False
    assert second["id"] == first["id"]
    listed = client.get("/api/v1/identities?q=priya").json()["identities"]
    assert len(listed) == 1


def test_login_identity_needs_no_contact_details(client):
    r = client.post("/api/v1/identities", json={"login_name": "alice"})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "login"
    assert r.json()["key"] == "login:alice"


def test_employee_identity_instead_of_contact_details(client):
    r = client.post("/api/v1/identities", json={"employee_id": "emp-42"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "employee"
    assert body["employee_id"] == "EMP-42"
    assert body["phone"] == "" and body["email"] == ""
    # Employee lookup by id, case-insensitive.
    found = client.get("/api/v1/identities/lookup", params={"identifier": "emp-42"}).json()
    assert found["id"] == body["id"]


def test_customer_requires_name_and_contact(client):
    r = client.post("/api/v1/identities", json={"customer_name": "No Contact"})
    assert r.status_code == 422
    assert client.post("/api/v1/identities", json={}).status_code == 422


def test_sessions_stack_under_one_identity(client):
    ident = client.post(
        "/api/v1/identities",
        json={"customer_name": "Ravi", "phone": "8888888888", "email": "ravi@example.com"},
    ).json()
    s1 = client.post(
        "/api/v1/sessions", json={"title": "First concern", "identity_id": ident["id"]}
    ).json()
    s2 = client.post(
        "/api/v1/sessions", json={"title": "New concern later", "identity_id": ident["id"]}
    ).json()
    assert s1["identity_id"] == ident["id"] and s2["identity_id"] == ident["id"]
    detail = client.get(f"/api/v1/identities/{ident['id']}").json()
    assert detail["session_count"] == 2
    titles = {s["title"] for s in detail["sessions"]}
    assert titles == {"First concern", "New concern later"}
    # Chat without a session id also links identity fields.
    chat = client.post(
        "/api/v1/chat",
        json={"message": "hi", "mode": "chat", "email": "ravi@example.com"},
    ).json()
    detail2 = client.get(f"/api/v1/identities/{ident['id']}").json()
    assert detail2["session_count"] == 3
    assert chat["session_id"]


def test_identity_required_blocks_anonymous(client):
    client.put("/api/v1/settings", json={"identity_required": True})
    r = client.post("/api/v1/sessions", json={"title": "Anonymous"})
    assert r.status_code == 422
    ok = client.post(
        "/api/v1/sessions",
        json={"title": "Tracked", "login_name": "bob"},
    )
    assert ok.status_code == 200, ok.text
    client.put("/api/v1/settings", json={"identity_required": False})


def test_lookup_404(client):
    assert (
        client.get(
            "/api/v1/identities/lookup", params={"identifier": "nobody@example.com"}
        ).status_code
        == 404
    )


def test_old_database_gets_identity_column(client, tmp_path):
    """Simulate a pre-v1.7 DB: a sessions table without identity_id.
    init_db must add the column so the app still boots and links."""
    import sqlite3

    from app.db import repo

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE sessions (id VARCHAR PRIMARY KEY, title VARCHAR,"
        " created_at FLOAT, updated_at FLOAT)"
    )
    conn.execute(
        "CREATE TABLE messages (id VARCHAR PRIMARY KEY, session_id VARCHAR,"
        " role VARCHAR, content TEXT, citations_json TEXT, meta_json TEXT,"
        " created_at FLOAT)"
    )
    conn.commit()
    conn.close()
    repo.init_db(f"sqlite:///{path}")
    conn = sqlite3.connect(path)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    conn.close()
    assert "identity_id" in cols
    # Restore the fixture DB for any later use in this test file.
    from app.core.config import get_settings

    repo.init_db(get_settings().database_url)
