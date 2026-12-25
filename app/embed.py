"""Text embeddings for InfraMind: Gemini in production, deterministic fake in tests.

- ``GeminiEmbedder``: batched calls to ``gemini-embedding-001`` through
  ``google-genai`` (the client is created lazily, so importing this module and
  running tests never touches the network).
- ``HashingEmbedder``: deterministic, dependency-free embedding of the sha256
  of each text; used by tests and offline builds. Same text -> same vector.
- ``EmbedCache``: content-hash -> vector store persisted as JSON, so identical
  chunk text is never embedded twice.
- ``CachingEmbedder``: wraps any embedder with an ``EmbedCache`` (embeds only
  cache misses, in batches, preserving input order).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Protocol, Sequence

import numpy as np

from app.config import get_settings

DEFAULT_BATCH_SIZE = 100


def content_hash(text: str) -> str:
    """Stable sha256 hex digest of a text (cache key)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Embedder(Protocol):
    model: str

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class HashingEmbedder:
    """Deterministic fake embedder: sha256 bytes -> dim floats in [-1, 1]."""

    def __init__(self, dim: int = 16) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim
        self.model = f"hashing-{dim}"

    def _embed(self, text: str) -> np.ndarray:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        raw = np.frombuffer(digest, dtype=np.uint8).astype(np.float32)
        vec = (raw / 127.5 - 1.0)[: self.dim]
        if vec.shape[0] < self.dim:  # dim > 32: tile the digest bytes
            repeats = (self.dim + len(vec) - 1) // len(vec)
            vec = np.tile(vec, repeats)[: self.dim]
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0 else vec

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.stack([self._embed(t) for t in texts]).astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed(text)


class GeminiEmbedder:
    """Gemini embeddings (default ``gemini-embedding-001``) in batches."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
        client: Any | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.embed_model
        self.batch_size = max(1, batch_size)
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            if not self.api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY is not set; cannot create the Gemini embeddings client"
                )
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        response = self.client.models.embed_content(model=self.model, contents=list(texts))
        embeddings = getattr(response, "embeddings", None)
        if embeddings is None:
            raise RuntimeError("Gemini embed_content returned no embeddings")
        return [list(item.values) for item in embeddings]

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            vectors.extend(self._embed_batch(batch))
        out = np.asarray(vectors, dtype=np.float32)
        if out.shape[0] != len(texts):
            raise RuntimeError(
                f"Gemini returned {out.shape[0]} embeddings for {len(texts)} texts"
            )
        return out

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_texts([text])[0]


class EmbedCache:
    """Content-hash -> vector cache persisted as a single JSON file."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._vectors: dict[str, list[float]] = {}
        if self.path is not None and self.path.is_file():
            self.load()

    def load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self._vectors = {k: list(map(float, v)) for k, v in data.get("vectors", {}).items()}

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "vectors": self._vectors}
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload), encoding="utf-8")
        tmp_path.replace(self.path)

    def __len__(self) -> int:
        return len(self._vectors)

    def __contains__(self, text_hash: str) -> bool:
        return text_hash in self._vectors

    def get(self, text_hash: str) -> np.ndarray | None:
        vec = self._vectors.get(text_hash)
        return None if vec is None else np.asarray(vec, dtype=np.float32)

    def put(self, text_hash: str, vector: Sequence[float]) -> None:
        self._vectors[text_hash] = [float(x) for x in vector]


class CachingEmbedder:
    """Wrap an embedder with a content-hash cache (embeds only cache misses)."""

    def __init__(self, inner: Embedder, cache: EmbedCache | None = None) -> None:
        self.inner = inner
        self.cache = cache if cache is not None else EmbedCache()
        self.embed_calls = 0  # number of texts sent to the inner embedder

    @property
    def model(self) -> str:
        return self.inner.model

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        hashes = [content_hash(t) for t in texts]
        missing: dict[str, str] = {}
        for text, digest in zip(texts, hashes):
            if digest not in self.cache and digest not in missing:
                missing[digest] = text
        computed: dict[str, np.ndarray] = {}
        if missing:
            fresh = self.inner.embed_texts(list(missing.values()))
            self.embed_calls += len(missing)
            for digest, vector in zip(missing.keys(), fresh):
                computed[digest] = np.asarray(vector, dtype=np.float32)
                self.cache.put(digest, vector)
            if self.cache.path is not None:
                self.cache.save()
        result: list[np.ndarray] = []
        for digest in hashes:
            vec = computed.get(digest)
            if vec is None:
                cached = self.cache.get(digest)
                if cached is None:  # pragma: no cover - guarded by `missing` above
                    raise RuntimeError(f"cache miss for {digest} after embedding")
                vec = cached
            result.append(vec)
        return np.stack(result).astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_texts([text])[0]

    def flush(self) -> None:
        self.cache.save()


def make_embedder(settings=None, cache_path: str | Path | None = None) -> Embedder:
    """Build the production embedder (Gemini with content-hash cache)."""
    settings = settings or get_settings()
    cache = EmbedCache(cache_path or (settings.index_dir / "embed_cache.json"))
    return CachingEmbedder(
        GeminiEmbedder(api_key=settings.gemini_api_key, model=settings.embed_model),
        cache,
    )
