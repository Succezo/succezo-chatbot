"""Ingestion service: background jobs for documents and tabular data.

Jobs run in a daemon thread and update the IngestJob row, so the UI can
poll ``GET /ingest/jobs/{id}``. Duplicate detection is by SHA-256 of the
file content per collection: re-uploading the same file updates nothing
and reports ``deduped: true`` instead of doubling the index.
"""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor

from app.db import repo
from app.rag.chunking import ChunkConfig, chunk_text
from app.rag.embeddings import get_embedder
from app.rag.loaders import load_document
from app.rag.vectorstore import get_vectorstore


def _hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class IngestService:
    def __init__(
        self,
        db_factory,
        chroma_dir: str,
        embedding_kind: str = "hash",
        embedding_model: str = "BAAI/bge-small-en-v1.5",
        uploads_dir: str | None = None,
    ) -> None:
        self.db_factory = db_factory
        self.chroma_dir = chroma_dir
        self.embedding_kind = embedding_kind
        self.embedding_model = embedding_model
        self.uploads_dir = uploads_dir

    def _index_chunks(self, collection: str, chunks: list[dict]) -> int:
        if not chunks:
            return 0
        store, _ = get_vectorstore(self.chroma_dir)
        embedder = get_embedder(self.embedding_kind, self.embedding_model)
        texts = [c["text"] for c in chunks]
        vecs = embedder.embed(texts)
        store.add(
            collection, [c["id"] for c in chunks], texts, vecs, [c["metadata"] for c in chunks]
        )
        return len(chunks)

    def ingest_documents(
        self, job_id: str, collection: str, files: list[tuple[str, bytes]], chunk_cfg: ChunkConfig
    ) -> None:
        db = self.db_factory()
        try:
            repo.update_job(db, job_id, "running")
            total, deduped, failed = 0, [], []
            for filename, content in files:
                # Per-file isolation (P1): v1.1 aborted the whole job on
                # the first bad file, discarding earlier successes from
                # the detail and leaving the user to guess what indexed.
                try:
                    digest = _hash(content)
                    existing = [
                        d for d in repo.list_documents(db, collection) if d.content_hash == digest
                    ]
                    if existing:
                        deduped.append(filename)
                        continue
                    # Save the upload so re-index / delete-by-document work later.
                    if self.uploads_dir:
                        from pathlib import Path

                        from app.core.security import safe_filename

                        up = Path(self.uploads_dir)
                        up.mkdir(parents=True, exist_ok=True)
                        (up / f"{digest}_{safe_filename(filename)}").write_bytes(content)
                    sections = load_document(filename, content)
                    chunks = []
                    for text, meta in sections:
                        for ch in chunk_text(
                            text, chunk_cfg, {**meta, "source": filename, "doc_hash": digest}
                        ):
                            chunks.append(
                                {
                                    "id": f"{digest[:12]}:{ch.index}",
                                    "text": ch.text,
                                    "metadata": ch.metadata,
                                }
                            )
                    n = self._index_chunks(collection, chunks)
                    repo.upsert_document(db, collection, filename, digest, n)
                    total += n
                except Exception as e:  # noqa: BLE001 - recorded per file, job continues
                    # v1.7 audit P1: a failed commit (e.g. unique-
                    # constraint race) leaves the session needing a
                    # rollback; without it, later files fail with
                    # PendingRollbackError even though they are fine.
                    db.rollback()
                    failed.append({"filename": filename, "error": str(e)})
            if failed and total == 0 and not deduped:
                repo.update_job(db, job_id, "error", error=str(failed))
            else:
                repo.update_job(
                    db, job_id, "done", {"chunks": total, "deduped": deduped, "failed": failed}
                )
        except Exception as e:  # job row records the error; never silent
            try:
                repo.update_job(db, job_id, "error", error=str(e))
            except ValueError:
                # Job already terminal (e.g. a duplicate update); do not
                # mask the original error with a transition error.
                pass
        finally:
            db.close()

    def ingest_url(
        self,
        job_id: str,
        collection: str,
        url: str,
        content: bytes,
        ext: str,
        chunk_cfg: ChunkConfig,
    ) -> None:
        """Index one fetched URL. Citations carry the full URL as source.

        The document registry stores the URL as the filename, so the
        Documents list shows where the content came from. The fetched
        bytes are saved under ``{hash}_{safe_filename(url)}`` so
        re-index can find them (see admin.reindex_document, which tries
        the safe name as a fallback).
        """
        from app.core.security import safe_filename

        db = self.db_factory()
        try:
            repo.update_job(db, job_id, "running")
            digest = _hash(content)
            if [d for d in repo.list_documents(db, collection) if d.content_hash == digest]:
                repo.update_job(db, job_id, "done", {"chunks": 0, "deduped": [url], "failed": []})
                return
            if self.uploads_dir:
                from pathlib import Path

                up = Path(self.uploads_dir)
                up.mkdir(parents=True, exist_ok=True)
                # Keep the extension: re-index parses by suffix, and an
                # extensionless URL would otherwise be unparseable later.
                (up / f"{digest}_{safe_filename(url)}{ext}").write_bytes(content)
            sections = load_document(f"page{ext}", content)
            chunks = []
            for text, meta in sections:
                for ch in chunk_text(
                    text, chunk_cfg, {**meta, "source": url, "url": url, "doc_hash": digest}
                ):
                    chunks.append(
                        {
                            "id": f"{digest[:12]}:{ch.index}",
                            "text": ch.text,
                            "metadata": ch.metadata,
                        }
                    )
            n = self._index_chunks(collection, chunks)
            repo.upsert_document(db, collection, url, digest, n)
            repo.update_job(db, job_id, "done", {"chunks": n, "deduped": [], "failed": []})
        except Exception as e:  # noqa: BLE001 - recorded on the job, never silent
            try:
                repo.update_job(db, job_id, "error", error=str(e))
            except ValueError:
                pass
        finally:
            db.close()

    def ingest_data_documents(
        self, job_id: str, collection: str, docs: list[dict], filename: str = "data"
    ) -> None:
        """Data (CSV/JSON) ingest. v1.7 audit P1: file and URL ingest
        upserted a Document row, but this path only indexed chunks —
        so /collections/{name}/documents and /collections counts
        silently omitted every data ingest, and delete-by-document
        could not find them. Now it upserts the same registry row
        (hash of the indexed texts, filename as source), so data
        documents are visible, countable and deletable like any other
        document. Re-index for a data document still goes through the
        generic upload path and returns 409 (its row rendering needs
        the original column mapping, which is not persisted) — that
        limitation is documented in the audit report, not hidden."""
        db = self.db_factory()
        try:
            repo.update_job(db, job_id, "running")
            chunks = [
                {"id": d["doc_id"], "text": d["text"], "metadata": d["metadata"]}
                for d in docs
                if d["text"].strip()
            ]
            n = self._index_chunks(collection, chunks)
            digest = _hash("\n".join(d["text"] for d in docs).encode())
            repo.upsert_document(db, collection, filename, digest, n)
            repo.update_job(db, job_id, "done", {"chunks": n, "rows": len(docs)})
        except Exception as e:
            repo.update_job(db, job_id, "error", error=str(e))
        finally:
            db.close()

    # Bounded worker pool (P1): v1.1 spawned an unbounded daemon thread
    # per ingest, so a burst of uploads could exhaust threads/memory.
    _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ingest")

    def run_in_background(self, target, *args):
        return self._executor.submit(target, *args)
