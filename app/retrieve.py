"""Hybrid retrieval over log chunks: BM25 keyword search + dense vectors, fused by RRF.

Keyword search is mandatory: exact identifiers (``401``, ``exit code 137``,
``missing columns ['price']``, ``lock``) must find their chunk even when the
dense side is weak or absent. Dense search (``app.store.VectorStore`` with a
Gemini or fake embedder) adds meaning-based recall; the two ranked lists are
combined with reciprocal rank fusion::

    score(chunk) = sum over lists of  weight / (rrf_k + rank)      # rank is 1-based

Ties break deterministically on chunk id so results are reproducible.

``BM25Okapi`` can return 0 or negative scores (a term present in more than half
the chunks gets a non-positive IDF); only chunks with a positive BM25 score are
treated as keyword hits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from rank_bm25 import BM25Okapi

from app.chunker import Chunk
from app.embed import Embedder
from app.store import SearchHit, VectorStore

DEFAULT_RRF_K = 60
DEFAULT_POOL = 20
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens (keeps numbers like 401 / 137 as tokens)."""
    return _TOKEN_RE.findall(text.lower())


@dataclass(frozen=True)
class HybridHit:
    """One fused search result."""

    chunk: Chunk
    score: float
    bm25_rank: int | None = None
    dense_rank: int | None = None
    bm25_score: float | None = None
    dense_score: float | None = None


def rrf_fuse(
    bm25_hits: Sequence[SearchHit],
    dense_hits: Sequence[SearchHit],
    *,
    k: int = 10,
    rrf_k: int = DEFAULT_RRF_K,
    bm25_weight: float = 1.0,
    dense_weight: float = 1.0,
) -> list[HybridHit]:
    """Reciprocal rank fusion of two ranked chunk lists (ranks are 1-based)."""
    merged: dict[str, dict] = {}
    for rank, hit in enumerate(bm25_hits, start=1):
        entry = merged.setdefault(hit.chunk.chunk_id, {"chunk": hit.chunk, "score": 0.0})
        entry["score"] += bm25_weight / (rrf_k + rank)
        entry["bm25_rank"] = rank
        entry["bm25_score"] = hit.score
    for rank, hit in enumerate(dense_hits, start=1):
        entry = merged.setdefault(hit.chunk.chunk_id, {"chunk": hit.chunk, "score": 0.0})
        entry["score"] += dense_weight / (rrf_k + rank)
        entry["dense_rank"] = rank
        entry["dense_score"] = hit.score
    def sort_key(entry: dict) -> tuple:
        # 1) fused score, 2) keyword matches win exact ties (BM25 top-1 == dense top-1),
        # 3) better individual rank, 4) chunk id for full determinism
        ranks = [r for r in (entry.get("bm25_rank"), entry.get("dense_rank")) if r is not None]
        return (
            -entry["score"],
            0 if entry.get("bm25_rank") is not None else 1,
            min(ranks),
            entry["chunk"].chunk_id,
        )

    ordered = sorted(merged.values(), key=sort_key)
    return [
        HybridHit(
            chunk=e["chunk"],
            score=e["score"],
            bm25_rank=e.get("bm25_rank"),
            dense_rank=e.get("dense_rank"),
            bm25_score=e.get("bm25_score"),
            dense_score=e.get("dense_score"),
        )
        for e in ordered[:k]
    ]


class HybridIndex:
    """BM25 + dense vector index over a list of chunks."""

    def __init__(
        self,
        chunks: Sequence[Chunk],
        store: VectorStore | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.chunks = list(chunks)
        self.store = store
        self.embedder = embedder
        if self.chunks:
            corpus = [tokenize(c.text) or ["_"] for c in self.chunks]
            self._bm25: BM25Okapi | None = BM25Okapi(corpus)
        else:
            self._bm25 = None
        self._by_id = {c.chunk_id: c for c in self.chunks}

    def __len__(self) -> int:
        return len(self.chunks)

    @classmethod
    def from_chunks(
        cls, chunks: Sequence[Chunk], embedder: Embedder | None = None
    ) -> "HybridIndex":
        """Build BM25 over ``chunks`` and (when an embedder is given) a vector index."""
        chunks = list(chunks)
        store: VectorStore | None = None
        if embedder is not None and chunks:
            store = VectorStore()
            store.build(chunks, embedder)
        return cls(store.chunks if store is not None else chunks, store, embedder)

    def save(self, directory: str | Path) -> Path:
        if self.store is None:
            raise ValueError("nothing to save: index has no vector store")
        return self.store.save(directory)

    @classmethod
    def load(
        cls, directory: str | Path, embedder: Embedder | None = None
    ) -> "HybridIndex":
        store = VectorStore.load(directory)
        return cls(store.chunks, store, embedder)

    def bm25_search(
        self, query: str, k: int = 10, stage: str | None = None
    ) -> list[SearchHit]:
        if self._bm25 is None or not self.chunks or k <= 0:
            return []
        tokens = tokenize(query)
        if not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        ranked = sorted(
            range(len(self.chunks)),
            key=lambda i: (-float(scores[i]), self.chunks[i].chunk_id),
        )
        hits: list[SearchHit] = []
        for i in ranked:
            score = float(scores[i])
            if score <= 0.0:
                break  # sorted descending: no positive-scoring chunks remain
            chunk = self.chunks[i]
            if stage is not None and chunk.stage != stage:
                continue
            hits.append(SearchHit(chunk=chunk, score=score))
            if len(hits) >= k:
                break
        return hits

    def dense_search(
        self,
        query: str,
        k: int = 10,
        stage: str | None = None,
        embedder: Embedder | None = None,
    ) -> list[SearchHit]:
        emb = embedder or self.embedder
        if self.store is None or emb is None or k <= 0:
            return []
        if not tokenize(query):
            return []  # nothing to embed (empty or punctuation-only query)
        return self.store.search_text(query, emb, k=k, stage=stage)

    def hybrid_search(
        self,
        query: str,
        k: int = 10,
        *,
        pool: int = DEFAULT_POOL,
        rrf_k: int = DEFAULT_RRF_K,
        bm25_weight: float = 1.0,
        dense_weight: float = 1.0,
        stage: str | None = None,
        embedder: Embedder | None = None,
    ) -> list[HybridHit]:
        """Fuse BM25 and dense results; falls back to BM25-only when dense is unavailable."""
        keyword_hits = self.bm25_search(query, k=pool, stage=stage)
        dense_hits = self.dense_search(query, k=pool, stage=stage, embedder=embedder)
        return rrf_fuse(
            keyword_hits,
            dense_hits,
            k=k,
            rrf_k=rrf_k,
            bm25_weight=bm25_weight,
            dense_weight=dense_weight,
        )

    def chunk_by_id(self, chunk_id: str) -> Chunk | None:
        return self._by_id.get(chunk_id)
