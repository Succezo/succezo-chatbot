from app.rag.chunking import ChunkConfig, chunk_text


def test_recursive_chunking_respects_size():
    text = "First sentence here. Second sentence here. " * 40
    chunks = chunk_text(text, ChunkConfig(strategy="recursive", chunk_size=100, chunk_overlap=10))
    assert chunks
    assert all(len(c.text) <= 130 for c in chunks)  # sentence units may slightly exceed
    assert all(c.text for c in chunks)


def test_fixed_chunking_and_empty():
    assert chunk_text("", ChunkConfig()) == []
    chunks = chunk_text("x" * 1000, ChunkConfig(strategy="fixed", chunk_size=200, chunk_overlap=50))
    assert len(chunks) >= 5
    assert chunks[0].text == "x" * 200


def test_sentence_strategy():
    chunks = chunk_text("One. Two. Three. Four.", ChunkConfig(strategy="sentence", chunk_size=12))
    assert len(chunks) >= 2
