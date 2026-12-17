from app.rag.embeddings import HashEmbedder
from app.rag.retriever import RetrievalParams, Retriever
from app.rag.vectorstore import InMemoryVectorStore


def _store_with_docs():
    store = InMemoryVectorStore()
    emb = HashEmbedder()
    texts = [
        "Refunds are available within 30 days with a receipt.",
        "Standard delivery takes 3 to 5 working days.",
        "The sky is blue on a clear day.",
    ]
    vecs = emb.embed(texts)
    store.add("default", ["1", "2", "3"], texts, vecs, [{"source": "faq.md"}] * 3)
    return store, emb


def test_hybrid_retrieval_ranks_refund_first():
    store, emb = _store_with_docs()
    r = Retriever(store, emb)
    chunks, debug = r.retrieve("refund policy", ["default"], RetrievalParams(top_k=2))
    assert chunks
    assert "Refund" in chunks[0].text or "refund" in chunks[0].text.lower()
    assert debug["bm25_used"] is True


def test_mmr_and_threshold():
    store, emb = _store_with_docs()
    r = Retriever(store, emb)
    chunks, _ = r.retrieve(
        "delivery", ["default"], RetrievalParams(top_k=2, use_mmr=True, similarity_threshold=0.0)
    )
    assert len(chunks) <= 2
