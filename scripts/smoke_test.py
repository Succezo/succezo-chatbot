"""Smoke test against a running backend (default http://localhost:8000).

Usage: python3 scripts/smoke_test.py [base_url]
Checks: health, session create, CSV ingest + job poll, grounded chat with
citations, strict-mode refusal, settings save. Exits non-zero on failure.
No model is required: without a model the chat step expects a grounded
extractive answer or a mock answer, both with citations where applicable.
"""

import base64
import json
import sys
import time
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8000"
API = f"{BASE}/api/v1"


def call(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read() or b"{}")


def main():
    health = call("GET", "/health")
    assert health["status"] == "ok", health
    print("health ok:", health["vectorstore"], health["llm_backend"])
    csv_text = "name,category,price\nAcme Widget,hardware,19.99\n"
    job = call(
        "POST",
        "/ingest/data",
        {
            "collection": "default",
            "filename": "sample.csv",
            "content_base64": base64.b64encode(csv_text.encode()).decode(),
        },
    )
    for _ in range(60):
        status = call("GET", f"/ingest/jobs/{job['job_id']}")
        if status["status"] in ("done", "error"):
            break
        time.sleep(0.5)
    assert status["status"] == "done", status
    print("csv ingest ok:", status["detail"])
    session = call("POST", "/sessions", {})
    chat = call(
        "POST",
        "/chat",
        {
            "session_id": session["id"],
            "message": "Acme Widget price",
            "collections": ["default"],
            "mode": "rag",
        },
    )
    assert chat["citations"], chat
    print("grounded chat ok, backend:", chat["backend"], "| citations:", len(chat["citations"]))
    strict = call(
        "POST",
        "/chat",
        {"session_id": session["id"], "message": "obscure xyz question", "mode": "rag_strict"},
    )
    assert strict["answer"] == "not found in knowledge base", strict
    print("strict refusal ok")
    saved = call("PUT", "/settings", {"temperature": 0.3})
    assert saved["overrides"]["temperature"] == 0.3
    print("settings ok — smoke test PASSED")


if __name__ == "__main__":
    main()
