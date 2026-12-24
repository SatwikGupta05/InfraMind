"""Local persistent vector store for log chunks (no Docker, no server).

The store keeps the chunks plus one unit-normalised vector per chunk, so a
cosine search is a single dot product. Persistence is three files inside an
index directory (default ``runs/_index/``):

    meta.json      format version, model name, dimension, chunk count
    chunks.jsonl   one JSON object per chunk (Chunk fields, timestamps in ISO)
    vectors.npy    float32 matrix, shape (n_chunks, dim), rows unit-normalised

``VectorStore.build(chunks, embedder)`` embeds chunk texts through any
``app.embed.Embedder`` (Gemini with content-hash cache in production,
``HashingEmbedder`` in tests) and ``search_vector`` / ``search_text`` return
``SearchHit``s ordered by descending cosine similarity with a deterministic
tie-break on chunk id.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from app.chunker import Chunk
from app.embed import Embedder

FORMAT_VERSION = 1
META_FILE = "meta.json"
CHUNKS_FILE = "chunks.jsonl"
VECTORS_FILE = "vectors.npy"


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float


def _normalize(matrix: np.ndarray) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix.reshape(1, -1)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def _chunk_to_json(chunk: Chunk) -> dict[str, Any]:
    return {
        "chunk_id": chunk.chunk_id,
        "run_id": chunk.run_id,
        "stage": chunk.stage,
        "status": chunk.status,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "text": chunk.text,
        "level_counts": dict(chunk.level_counts),
        "ts_start": chunk.ts_start.isoformat() if chunk.ts_start else None,
        "ts_end": chunk.ts_end.isoformat() if chunk.ts_end else None,
        "log_file": chunk.log_file,
    }


def _chunk_from_json(data: dict[str, Any]) -> Chunk:
    ts_start = data.get("ts_start")
    ts_end = data.get("ts_end")
    return Chunk(
        chunk_id=data["chunk_id"],
        run_id=data["run_id"],
        stage=data["stage"],
        status=data["status"],
        start_line=int(data["start_line"]),
        end_line=int(data["end_line"]),
        text=data["text"],
        level_counts=dict(data.get("level_counts") or {}),
        ts_start=datetime.fromisoformat(ts_start) if ts_start else None,
        ts_end=datetime.fromisoformat(ts_end) if ts_end else None,
        log_file=data.get("log_file"),
    )


class VectorStore:
    """In-memory vector index with JSON/NPY persistence."""

    def __init__(self, model: str | None = None) -> None:
        self.model = model
        self.chunks: list[Chunk] = []
        self.vectors: np.ndarray = np.zeros((0, 0), dtype=np.float32)

    def __len__(self) -> int:
        return len(self.chunks)

    @property
    def dim(self) -> int:
        return int(self.vectors.shape[1]) if self.vectors.ndim == 2 else 0

    def add(self, chunks: Sequence[Chunk], vectors: np.ndarray) -> None:
        if not chunks:
            return
        matrix = _normalize(vectors)
        if matrix.shape[0] != len(chunks):
            raise ValueError(f"got {matrix.shape[0]} vectors for {len(chunks)} chunks")
        if self.vectors.size and self.vectors.shape[1] != matrix.shape[1]:
            raise ValueError(
                f"dimension mismatch: store has {self.vectors.shape[1]}, got {matrix.shape[1]}"
            )
        self.chunks.extend(chunks)
        if self.vectors.size == 0:
            self.vectors = matrix
        else:
            self.vectors = np.vstack([self.vectors, matrix])

    def build(self, chunks: Sequence[Chunk], embedder: Embedder) -> int:
        """Embed and add chunks; returns how many chunks were added."""
        chunks = list(chunks)
        if not chunks:
            return 0
        vectors = embedder.embed_texts([chunk.text for chunk in chunks])
        self.add(chunks, vectors)
        self.model = getattr(embedder, "model", None) or self.model
        return len(chunks)

    def search_vector(
        self, vector: np.ndarray, k: int = 5, stage: str | None = None
    ) -> list[SearchHit]:
        if not self.chunks or k <= 0:
            return []
        query = _normalize(vector)[0]
        if query.shape[0] != self.dim:
            raise ValueError(f"query dim {query.shape[0]} != index dim {self.dim}")
        scores = self.vectors @ query
        order = sorted(
            range(len(self.chunks)),
            key=lambda i: (-float(scores[i]), self.chunks[i].chunk_id),
        )
        hits: list[SearchHit] = []
        for i in order:
            chunk = self.chunks[i]
            if stage is not None and chunk.stage != stage:
                continue
            hits.append(SearchHit(chunk=chunk, score=float(scores[i])))
            if len(hits) >= k:
                break
        return hits

    def search_text(
        self, text: str, embedder: Embedder, k: int = 5, stage: str | None = None
    ) -> list[SearchHit]:
        return self.search_vector(embedder.embed_query(text), k=k, stage=stage)

    def save(self, directory: str | Path) -> Path:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / CHUNKS_FILE).write_text(
            "\n".join(json.dumps(_chunk_to_json(c)) for c in self.chunks)
            + ("\n" if self.chunks else ""),
            encoding="utf-8",
        )
        np.save(directory / VECTORS_FILE, self.vectors.astype(np.float32))
        meta = {
            "version": FORMAT_VERSION,
            "model": self.model,
            "dim": self.dim,
            "count": len(self.chunks),
            "normalized": True,
        }
        (directory / META_FILE).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        return directory

    @classmethod
    def load(cls, directory: str | Path) -> "VectorStore":
        directory = Path(directory)
        meta_path = directory / META_FILE
        if not meta_path.is_file():
            raise FileNotFoundError(f"no vector index in {directory} (missing {META_FILE})")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("version") != FORMAT_VERSION:
            raise ValueError(
                f"unsupported index version {meta.get('version')} (expected {FORMAT_VERSION})"
            )
        store = cls(model=meta.get("model"))
        chunks_path = directory / CHUNKS_FILE
        if chunks_path.is_file():
            chunks = [
                _chunk_from_json(json.loads(line))
                for line in chunks_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        else:
            chunks = []
        try:
            vectors = np.load(directory / VECTORS_FILE)
        except Exception as exc:  # empty file, bad magic, truncated array, ...
            raise ValueError(f"corrupt index in {directory}: cannot read {VECTORS_FILE}") from exc
        if vectors.size == 0:
            vectors = np.zeros((0, int(meta.get("dim") or 0)), dtype=np.float32)
        if vectors.shape[0] != len(chunks) or len(chunks) != int(meta.get("count", len(chunks))):
            raise ValueError(
                f"corrupt index in {directory}: {len(chunks)} chunks, {vectors.shape[0]} rows, "
                f"meta count {meta.get('count')}"
            )
        store.chunks = chunks
        store.vectors = vectors.astype(np.float32)
        return store

    def stage_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for chunk in self.chunks:
            counts[chunk.stage] = counts.get(chunk.stage, 0) + 1
        return counts
