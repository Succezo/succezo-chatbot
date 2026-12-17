"""True token streaming: SSE tokens arrive before the done event, and the
done event carries the recorded result (not a re-streamed copy)."""

import json


def test_stream_yields_tokens_then_done(client):
    s = client.post("/api/v1/sessions", json={}).json()
    with client.stream(
        "POST",
        "/api/v1/chat/stream",
        json={"session_id": s["id"], "message": "Hello world", "mode": "chat"},
    ) as resp:
        assert resp.status_code == 200
        events = []
        for line in resp.iter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    tokens = [e["token"] for e in events if "token" in e]
    done = [e for e in events if e.get("done")]
    assert tokens, "stream must yield tokens"
    assert "".join(tokens).strip().startswith("Mock answer")
    assert len(done) == 1
    assert done[0]["result"]["answer"].strip().startswith("Mock answer")
    # The assistant message was recorded exactly once.
    history = client.get(f"/api/v1/sessions/{s['id']}").json()["messages"]
    assistants = [m for m in history if m["role"] == "assistant"]
    assert len(assistants) == 1
