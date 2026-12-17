"""Retriever: vector + BM25 hybrid (RRF), MMR, optional rerank, debug info.

BM25 is implemented twice: rank-bm25 when installed, otherwise a small
TF-IDF-style scorer in this module (same call shape, documented). The
hybrid score is Reciprocal Rank Fusion:
  rrf(d) = sum_over_systems 1 / (k + rank(d)),  k=60.
MMR then re-selects for diversity: lambda * relevance - (1-lambda) * max
similarity to already-selected chunks. Reranking uses a cross-encoder
when installed; otherwise it is a no-op and ``reranked`` is False in the
debug output — never a silent fake rerank.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from app.core.security import sanitise_context
from app.rag.embeddings import Embedder

TOKEN_RE = re.compile(r"[a-z0-9]+")
STOP = set("a an the is are was were be been of to in on for with and or by at from as".split())


@dataclass
class RetrievedChunk:
    id: str
    text: str
    source: str
    score: float
    metadata: dict = field(default_factory=dict)
    vector_rank: int | None = None
    bm25_rank: int | None = None
    vector_score: float = 0.0
    bm25_score: float = 0.0


@dataclass
class RetrievalParams:
    top_k: int = 5
    similarity_threshold: float = 0.0
    hybrid_weight: float = 0.5  # 0 = BM25 only, 1 = vector only (pre-RRF blend hint)
    mmr_lambda: float = 0.7
    use_mmr: bool = True
    rerank: bool = False
    token_budget: int = 3000


def _stem(t: str) -> str:
    """Plural stemming only ('refunds' -> 'refund'), so a query for
    'refund policy' matches a chunk about 'refunds'. No aggressive
    stemming: over-stemming hurts precision on short KB text."""
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        return t[:-1]
    return t


def _tokens(text: str) -> list[str]:
    return [_stem(t) for t in TOKEN_RE.findall(text.lower()) if t not in STOP]


class SimpleBM25:
    """Minimal BM25 (k1=1.5, b=0.75) over a corpus, used when rank-bm25 is absent."""

    def __init__(self, docs: list[list[str]]) -> None:
        self.docs = docs
        self.avgdl = sum(len(d) for d in docs) / max(1, len(docs))
        df: dict[str, int] = {}
        for d in docs:
            for t in set(d):
                df[t] = df.get(t, 0) + 1
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for doc in self.docs:
            dl = len(doc) or 1
            s = 0.0
            for t in query:
                f = doc.count(t)
                if f:
                    s += (
                        self.idf.get(t, 0.0)
                        * (f * 2.5)
                        / (f + 1.5 * (1 - 0.75 + 0.75 * dl / self.avgdl))
                    )
            out.append(s)
        return out


def _mmr_select(
    candidates: list[RetrievedChunk], embedder: Embedder, top_k: int, lam: float
) -> list[RetrievedChunk]:
    if not candidates:
        return []
    texts = [c.text for c in candidates]
    vecs = embedder.embed(texts)
    selected: list[int] = []
    rest = list(range(len(candidates)))
    while rest and len(selected) < top_k:
        best, best_val = None, -1e9
        for i in rest:
            sim = max((_cos(vecs[i], vecs[j]) for j in selected), default=0.0)
            val = lam * candidates[i].score - (1 - lam) * sim
            if val > best_val:
                best, best_val = i, val
        if best is None:
            break
        selected.append(best)
        rest.remove(best)
    return [candidates[i] for i in selected]


def _cos(a: list[float], b: list[float]) -> float:
    den = (math.sqrt(sum(x * x for x in a)) or 1.0) * (math.sqrt(sum(y * y for y in b)) or 1.0)
    return sum(x * y for x, y in zip(a, b)) / den


class Retriever:
    def __init__(self, vectorstore, embedder: Embedder) -> None:
        self.store = vectorstore
        self.embedder = embedder
        # BM25 corpus cache, keyed by collection versions (see
        # vectorstore.collection_version). A version bump on any
        # add/delete invalidates it, so it can never go stale.
        self._corpus_cache: dict = {}

    def rewrite_query(self, query: str, history: list[dict[str, str]]) -> str:
        """Lightweight history-aware rewrite, applied ONLY to short or
        pronoun-heavy follow-ups ('and its price?', 'what about it?').
        Applying it to a full new question would pollute retrieval with
        the previous topic — a bug that strict mode exposed: a new
        out-of-scope question inherited the last topic's terms and
        falsely 'found' evidence. This is deterministic, not an LLM rewrite."""
        if not history:
            return query
        qtok = _tokens(query)
        pronouns = {"it", "its", "they", "them", "this", "that", "there", "here"}
        raw = set(TOKEN_RE.findall(query.lower()))
        if len(qtok) >= 4 and not (raw & pronouns):
            return query
        prev = [m["content"] for m in history if m.get("role") == "user"][-1:]
        if not prev:
            return query
        extra = " ".join(t for t in _tokens(prev[0]) if t not in qtok)[:200]
        return f"{query} {extra}".strip() if extra else query

    def retrieve(
        self,
        query: str,
        collections: list[str],
        params: RetrievalParams,
        filters: dict | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> tuple[list[RetrievedChunk], dict]:
        q = self.rewrite_query(query, history or [])
        q_emb = self.embedder.embed([q])[0]
        # Vector side (per collection, merged).
        vec_hits: list[dict] = []
        for col in collections:
            vec_hits.extend(self.store.query(col, q_emb, params.top_k * 3, filters))
        vec_hits.sort(key=lambda h: h["score"], reverse=True)
        # BM25 side (v1.1 fix): score the FULL corpus in the selected
        # collections via get_all(), not only the vector candidates. A
        # pure keyword match outside the vector top-k can now win.
        # get_all() is cheap for KB-sized collections; for very large
        # collections it is the documented trade-off of hybrid search.
        corpus: list[dict] = []
        seen_ids: set[str] = set()
        get_all = getattr(self.store, "get_all", None)
        cache_key = None
        if callable(get_all):
            from app.rag.vectorstore import collection_version

            cache_key = (
                tuple(collections),
                tuple(collection_version(c) for c in collections),
                tuple(sorted(filters.items())) if filters else None,
            )
            cached = self._corpus_cache.get(cache_key)
            if cached is not None:
                corpus, bm25 = cached
            else:
                for col in collections:
                    try:
                        for row in get_all(col):
                            if filters and any(
                                row.get("metadata", {}).get(k) != v for k, v in filters.items()
                            ):
                                continue
                            if row["id"] not in seen_ids:
                                seen_ids.add(row["id"])
                                corpus.append(row)
                    except Exception:
                        pass
                if corpus:
                    try:
                        from rank_bm25 import BM25Okapi

                        bm25 = BM25Okapi([_tokens(h["text"]) for h in corpus])
                    except Exception:
                        bm25 = SimpleBM25([_tokens(h["text"]) for h in corpus])
                    if len(self._corpus_cache) >= 20:
                        self._corpus_cache.clear()
                    self._corpus_cache[cache_key] = (corpus, bm25)
        if not corpus:
            # Store without get_all: fall back to vector hits as corpus,
            # with BM25 computed over them (the pre-cache behaviour).
            corpus = vec_hits
            try:
                from rank_bm25 import BM25Okapi

                bm25 = BM25Okapi([_tokens(h["text"]) for h in corpus])
            except Exception:
                bm25 = SimpleBM25([_tokens(h["text"]) for h in corpus])
        qtok = _tokens(q)
        if bm25 is None:
            bm25_scores = [0.0] * len(corpus)
        elif hasattr(bm25, "get_scores"):
            bm25_scores = list(bm25.get_scores(qtok))
        else:
            bm25_scores = bm25.scores(qtok)
        vec_rank = {h["id"]: i for i, h in enumerate(sorted(vec_hits, key=lambda x: -x["score"]))}
        bm25_rank = {
            corpus[idx]["id"]: rank
            for rank, idx in enumerate(sorted(range(len(corpus)), key=lambda i: -bm25_scores[i]))
        }
        rrf: dict[str, float] = {}
        for hid, r in vec_rank.items():
            rrf[hid] = rrf.get(hid, 0.0) + 1.0 / (60 + r)
        for i, h in enumerate(corpus):
            rrf[h["id"]] = rrf.get(h["id"], 0.0) + 1.0 / (60 + bm25_rank[h["id"]])
        by_id = {h["id"]: h for h in corpus}
        vec_score = {h["id"]: h["score"] for h in vec_hits}
        bm25_by_id = {h["id"]: float(bm25_scores[i]) for i, h in enumerate(corpus)}
        merged = [
            RetrievedChunk(
                id=hid,
                text=sanitise_context(by_id[hid]["text"]),
                source=str(by_id[hid]["metadata"].get("source", "unknown")),
                score=round(s, 4),
                metadata=dict(by_id[hid]["metadata"]),
                vector_rank=vec_rank.get(hid),
                bm25_rank=bm25_rank.get(hid),
                vector_score=vec_score.get(hid, 0.0),
                bm25_score=bm25_by_id.get(hid, 0.0),
            )
            for hid, s in sorted(rrf.items(), key=lambda kv: -kv[1])
        ]

        # Evidence gate (RRF rank alone is not evidence: with one candidate
        # in the store its rank is 0 even if it is irrelevant). A chunk
        # counts only with a keyword hit (BM25 > 0, vector >= threshold)
        # or a genuinely strong vector match (>= max(threshold, 0.2)).
        def _is_evidence(c: RetrievedChunk) -> bool:
            if c.bm25_score > 0:
                return c.vector_score >= params.similarity_threshold
            return c.vector_score >= max(params.similarity_threshold, 0.2)

        merged = [c for c in merged if _is_evidence(c)]
        if params.use_mmr:
            merged = _mmr_select(merged, self.embedder, params.top_k, params.mmr_lambda)
        else:
            merged = merged[: params.top_k]
        reranked = False
        if params.rerank:
            merged, reranked = self._rerank(q, merged)
        debug = {
            "rewritten_query": q,
            "vector_hits": len(vec_hits),
            "bm25_used": True,
            "reranked": reranked,
            "chunks": [
                {
                    "id": c.id,
                    "source": c.source,
                    "score": c.score,
                    "vector_rank": c.vector_rank,
                    "bm25_rank": c.bm25_rank,
                }
                for c in merged
            ],
        }
        return merged, debug

    def _rerank(
        self, query: str, chunks: list[RetrievedChunk]
    ) -> tuple[list[RetrievedChunk], bool]:
        try:
            from sentence_transformers import CrossEncoder

            model = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
            scores = model.predict([(query, c.text) for c in chunks])
            order = sorted(range(len(chunks)), key=lambda i: -float(scores[i]))
            return [chunks[i] for i in order], True
        except Exception:
            return chunks, False


def approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def assemble_context(chunks: list[RetrievedChunk], token_budget: int) -> str:
    """Assemble context within a token budget, deduplicating identical text."""
    seen: set[str] = set()
    parts: list[str] = []
    used = 0
    for i, c in enumerate(chunks, start=1):
        if c.text in seen:
            continue
        seen.add(c.text)
        block = f"[{i}] Source: {c.source}\n{c.text}"
        cost = approx_tokens(block)
        if used + cost > token_budget and parts:
            break
        parts.append(block)
        used += cost
    return "\n\n".join(parts)
