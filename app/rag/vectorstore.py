"""Vector store behind an abstract interface (swap Chroma for FAISS/Qdrant).

``VectorStore`` protocol: add (upsert) / query / get_all / delete_where /
delete_collection / list / count.
- ``ChromaVectorStore``: persistent ChromaDB, used when chromadb is installed.
- ``InMemoryVectorStore``: pure-Python cosine search, same interface, used
  for tests and when ChromaDB is unavailable. The choice is reported by
  ``/api/v1/health`` so a fallback is never mistaken for Chroma.
Collections are namespaces: one collection per KB namespace, and a chat
may query several collections at once.

v1.1 fixes: ``add`` is now a true upsert (Chroma ``add`` with an existing
ID raised; the in-memory store silently skipped updates), ``get_all``
gives BM25 the full corpus instead of only vector candidates, and
``delete_where`` lets a single document's chunks be removed. Chroma
clients are cached per persist directory instead of recreated per call.
"""

from __future__ import annotations

import math
from typing import Protocol


class VectorStore(Protocol):
    def add(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict],
    ) -> None: ...

    def query(
        self, collection: str, query_embedding: list[float], top_k: int, filters: dict | None = None
    ) -> list[dict]: ...

    def get_all(self, collection: str) -> list[dict]: ...

    def delete_where(self, collection: str, filters: dict) -> None: ...

    def delete_collection(self, collection: str) -> None: ...

    def list_collections(self) -> list[str]: ...

    def count(self, collection: str) -> int: ...


def _cosine(a: list[float], b: list[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    den = (math.sqrt(sum(x * x for x in a)) or 1.0) * (math.sqrt(sum(y * y for y in b)) or 1.0)
    return num / den


# Per-collection write version, bumped on every add/delete. The
# retriever caches its BM25 corpus keyed by this version, so a cached
# corpus can never survive an ingest/delete in the same process
# (the staleness bug a naive TTL cache would have introduced).
_COLLECTION_VERSIONS: dict[str, int] = {}


def collection_version(collection: str) -> int:
    return _COLLECTION_VERSIONS.get(collection, 0)


def _bump(collection: str) -> None:
    _COLLECTION_VERSIONS[collection] = _COLLECTION_VERSIONS.get(collection, 0) + 1


class InMemoryVectorStore:
    def __init__(self) -> None:
        self._data: dict[str, list[dict]] = {}

    def add(self, collection, ids, texts, embeddings, metadatas):
        _bump(collection)
        store = self._data.setdefault(collection, [])
        by_id = {d["id"]: d for d in store}
        for i, text, emb, meta in zip(ids, texts, embeddings, metadatas):
            if i in by_id:  # upsert: replace, don't duplicate or skip
                by_id[i].update({"text": text, "embedding": emb, "metadata": meta})
            else:
                row = {"id": i, "text": text, "embedding": emb, "metadata": meta}
                store.append(row)
                by_id[i] = row

    def query(self, collection, query_embedding, top_k, filters=None):
        rows = self._data.get(collection, [])
        scored = []
        for d in rows:
            if filters and any(d["metadata"].get(k) != v for k, v in filters.items()):
                continue
            scored.append(
                {
                    "id": d["id"],
                    "text": d["text"],
                    "metadata": d["metadata"],
                    "score": _cosine(query_embedding, d["embedding"]),
                }
            )
        scored.sort(key=lambda r: r["score"], reverse=True)
        return scored[:top_k]

    def get_all(self, collection):
        return [
            {"id": d["id"], "text": d["text"], "metadata": d["metadata"]}
            for d in self._data.get(collection, [])
        ]

    def delete_where(self, collection, filters):
        _bump(collection)
        rows = self._data.get(collection, [])
        self._data[collection] = [
            d for d in rows if not all(d["metadata"].get(k) == v for k, v in filters.items())
        ]

    def delete_collection(self, collection):
        _bump(collection)
        self._data.pop(collection, None)

    def list_collections(self):
        return sorted(self._data.keys())

    def count(self, collection):
        return len(self._data.get(collection, []))


class ChromaVectorStore:
    def __init__(self, persist_dir: str) -> None:
        try:
            import chromadb
        except ImportError as e:
            raise RuntimeError("chromadb is not installed") from e
        self._client = chromadb.PersistentClient(path=persist_dir)

    def _col(self, collection):
        # Cosine space is essential: query() converts distance to a
        # 0..1 score as 1 - distance, which is only valid for cosine.
        # Chroma's default is L2, which gave negative scores and broke
        # the retriever's evidence gate (a real v1.1 bug).
        return self._client.get_or_create_collection(collection, metadata={"hnsw:space": "cosine"})

    def add(self, collection, ids, texts, embeddings, metadatas):
        _bump(collection)
        col = self._col(collection)
        # Chroma add() raises on duplicate IDs, so upsert = delete then add.
        # v1.7 audit P1: the pre-delete failure was swallowed, turning a
        # real vector failure into a confusing duplicate-ID error from
        # add() while the caller believed the upsert had succeeded.
        # Now a genuine delete failure propagates, so the caller can
        # keep its DB row and report the failure instead of deleting it.
        col.delete(ids=[i for i in ids if i])
        # Chroma metadata values must be str/int/float/bool; coerce anything else.
        clean = [
            {k: (v if isinstance(v, (str, int, float, bool)) else str(v)) for k, v in m.items()}
            for m in metadatas
        ]
        col.add(ids=ids, documents=texts, embeddings=embeddings, metadatas=clean)

    def query(self, collection, query_embedding, top_k, filters=None):
        try:
            col = self._client.get_collection(collection)
        except Exception:
            return []
        res = col.query(query_embeddings=[query_embedding], n_results=top_k, where=filters or None)
        out = []
        for i, doc, meta, dist in zip(
            res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]
        ):
            out.append({"id": i, "text": doc, "metadata": meta, "score": 1.0 - float(dist)})
        return out

    def get_all(self, collection):
        try:
            col = self._client.get_collection(collection)
        except Exception:
            return []
        res = col.get(include=["documents", "metadatas"])
        return [
            {"id": i, "text": doc, "metadata": meta}
            for i, doc, meta in zip(res["ids"], res["documents"], res["metadatas"])
        ]

    def delete_where(self, collection, filters):
        _bump(collection)
        # v1.7 audit P1: previously every failure was swallowed, so a
        # document delete could delete the DB row while its vectors
        # stayed retrievable forever (nothing could delete them again).
        # A missing collection is still a benign no-op; a real delete
        # failure now propagates so the caller keeps the DB row.
        try:
            col = self._client.get_collection(collection)
        except Exception:
            return
        col.delete(where=filters)

    def delete_collection(self, collection):
        _bump(collection)
        try:
            self._client.delete_collection(collection)
        except Exception:
            # Missing collection is a no-op; other failures must not be
            # hidden from a caller that is about to delete DB rows.
            if collection not in self.list_collections():
                return
            raise

    def list_collections(self):
        return [c.name for c in self._client.list_collections()]

    def count(self, collection):
        try:
            return self._client.get_collection(collection).count()
        except Exception:
            return 0


_MEMORY_SINGLETON: InMemoryVectorStore | None = None
_CHROMA_CLIENTS: dict[str, ChromaVectorStore] = {}


def get_vectorstore(persist_dir: str) -> tuple[VectorStore, str]:
    """Returns (store, backend_name). Chroma if available, else in-memory.

    Chroma clients are cached per directory; the in-memory store is a
    process-wide singleton. Without the singleton, an ingest call and a
    later chat call would each get an empty store and retrieval would
    silently return nothing.
    """
    global _MEMORY_SINGLETON
    if persist_dir in _CHROMA_CLIENTS:
        return _CHROMA_CLIENTS[persist_dir], "chromadb"
    try:
        store = ChromaVectorStore(persist_dir)
        _CHROMA_CLIENTS[persist_dir] = store
        return store, "chromadb"
    except Exception:
        if _MEMORY_SINGLETON is None:
            _MEMORY_SINGLETON = InMemoryVectorStore()
        return _MEMORY_SINGLETON, "in_memory"
