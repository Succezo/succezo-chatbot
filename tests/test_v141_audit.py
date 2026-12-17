"""v1.4.1 audit fixes: starter_questions is a first-class setting."""


def test_starter_questions_validated_not_unknown(client):
    r = client.put(
        "/api/v1/settings",
        json={"starter_questions": ["What is a quokka?", "Summarise the guide."]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["unknown_keys"] == []
    assert client.get("/api/v1/settings").json()["overrides"]["starter_questions"] == [
        "What is a quokka?",
        "Summarise the guide.",
    ]
    # Wrong type is rejected, not silently stored.
    bad = client.put("/api/v1/settings", json={"starter_questions": "not a list"})
    assert bad.status_code == 400
