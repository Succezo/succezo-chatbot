"""v1.3 regression tests: every gap closed in the 'fix all' pass."""

from app.rag.embeddings import HashEmbedder
from app.rag.retriever import RetrievalParams, Retriever
from app.rag.vectorstore import InMemoryVectorStore, collection_version


def test_chunk_strategy_validation_matches_implementation(client):
    # v1.2 allowed 'markdown' etc, which silently fell back to recursive.
    r = client.post(
        "/api/v1/ingest/documents",
        data={"collection": "default", "strategy": "markdown"},
        files={"files": ("a.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 400
    r = client.post(
        "/api/v1/ingest/documents",
        data={"collection": "default", "strategy": "semantic"},
        files={"files": ("a.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 200


def test_settings_chunk_strategy_validation(client):
    assert client.put("/api/v1/settings", json={"chunk_strategy": "markdown"}).status_code == 400
    assert client.put("/api/v1/settings", json={"chunk_strategy": "semantic"}).status_code == 200


def test_bm25_cache_invalidates_on_add():
    store = InMemoryVectorStore()
    emb = HashEmbedder()
    r = Retriever(store, emb)
    store.add(
        "default",
        ["1"],
        ["Cats sleep all day."],
        emb.embed(["Cats sleep all day."]),
        [{"source": "a"}],
    )
    chunks, _ = r.retrieve("cats", ["default"], RetrievalParams(top_k=5))
    assert any("Cats" in c.text for c in chunks)
    # Add a new, better-matching chunk: the next query must see it,
    # even though the corpus was cached after the first query.
    store.add(
        "default",
        ["2"],
        ["Cats cats cats are wonderful cats."],
        emb.embed(["Cats cats cats are wonderful cats."]),
        [{"source": "b"}],
    )
    assert collection_version("default") >= 2
    chunks, _ = r.retrieve("cats", ["default"], RetrievalParams(top_k=5))
    assert any(c.id == "2" for c in chunks)


def test_backup_includes_readme_and_valid_db(client):
    import io
    import sqlite3
    import zipfile

    from frontend.api_client import get_bytes  # noqa: F401  (import check only)

    r = client.get("/api/v1/admin/backup")
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert "BACKUP_README.txt" in z.namelist()
    assert "app.db" in z.namelist()
    # The hot-copied DB must be a valid SQLite file, not a torn copy.
    data = z.read("app.db")
    assert data[:6] == b"SQLite"
    conn = sqlite3.connect(":memory:")
    conn.deserialize(data)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "sessions" in tables


def test_restore_script_rejects_bad_zip(tmp_path):
    import subprocess
    import sys
    import zipfile
    from pathlib import Path

    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("not_a_db.txt", "hello")
    script = Path(__file__).resolve().parents[1] / "scripts" / "restore_backup.py"
    result = subprocess.run(
        [sys.executable, str(script), str(bad), "--data-dir", str(tmp_path), "--force"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "app.db" in result.stdout
