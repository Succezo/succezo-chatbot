from app.rag.prompt_builder import NOT_FOUND, build_messages, extractive_answer
from app.rag.retriever import RetrievedChunk


def test_strict_prompt_contains_rule_and_context():
    chunk = RetrievedChunk(id="1", text="Refunds within 30 days.", source="faq.md", score=0.9)
    msgs = build_messages(
        "Be helpful.", "What is the refund policy?", [chunk], [], "rag_strict", 4096, 512
    )
    joined = " ".join(m["content"] for m in msgs)
    assert NOT_FOUND in joined
    assert "Refunds within 30 days" in joined
    assert "<retrieved>" in joined


def test_extractive_answer_no_chunks():
    assert extractive_answer([]) == NOT_FOUND


def test_history_trimmed_to_fit_ctx():
    hist = [{"role": "user", "content": "x" * 5000}, {"role": "user", "content": "hello"}]
    msgs = build_messages("Sys.", "hi?", [], hist, "chat", 1024, 256)
    # Oldest long turn must have been dropped to fit.
    assert not any("x" * 100 in m["content"] for m in msgs)
