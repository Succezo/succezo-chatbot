"""ChromaDB persistence: ingest, drop the store object, re-open, query again.
Skipped when chromadb is not installed (the in-memory fallback is then used)."""

import pytest

from app.rag.embeddings import HashEmbedder
from app.rag.vectorstore import ChromaVectorStore

pytest.importorskip("chromadb", reason="chromadb not installed")


def test_chroma_persists_across_reopen(tmp_path):
    emb = HashEmbedder()
    store = ChromaVectorStore(str(tmp_path))
    texts = ["Refunds are available within 30 days with a receipt."]
    store.add(
        "default", ["doc1"], texts, emb.embed(texts), [{"source": "faq.md", "doc_hash": "abc"}]
    )
    assert store.count("default") == 1
    # Re-open a fresh client on the same directory: data must still be there.
    store2 = ChromaVectorStore(str(tmp_path))
    assert store2.count("default") == 1
    hits = store2.query("default", emb.embed(["refund policy"])[0], 5)
    assert hits and "Refund" in hits[0]["text"]
    # Upsert: same ID, new text — count must stay 1, text must update.
    store2.add(
        "default",
        ["doc1"],
        ["Delivery takes 3 days."],
        emb.embed(["Delivery takes 3 days."]),
        [{"source": "faq.md", "doc_hash": "abc"}],
    )
    assert store2.count("default") == 1
    assert store2.get_all("default")[0]["text"] == "Delivery takes 3 days."
    # delete_where removes by metadata.
    store2.delete_where("default", {"doc_hash": "abc"})
    assert store2.count("default") == 0


def test_chroma_bm25_full_corpus(tmp_path):
    """A keyword-only chunk outside the vector top-k must still be found:
    BM25 now scores the full corpus, not just vector candidates."""
    from app.rag.retriever import RetrievalParams, Retriever

    emb = HashEmbedder()
    store = ChromaVectorStore(str(tmp_path))
    texts = [
        "Zebra stripes are unique to each animal and quite distinctive.",
        "Refunds are available within 30 days with a receipt.",
    ]
    store.add(
        "default", ["z", "r"], texts, emb.embed(texts), [{"source": "a.md"}, {"source": "faq.md"}]
    )
    retriever = Retriever(store, emb)
    chunks, _ = retriever.retrieve("refund", ["default"], RetrievalParams(top_k=5))
    assert chunks and "Refund" in chunks[0].text
