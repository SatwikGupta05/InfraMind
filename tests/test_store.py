"""Tests for the embedder/cache (app/embed.py) and vector store (app/store.py)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app import chunker, embed, parser, store
from app.chunker import Chunk
from app.embed import CachingEmbedder, EmbedCache, GeminiEmbedder, HashingEmbedder, content_hash
from app.store import VectorStore
from lab import gen_runs, real_adapter


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


def _chunk(chunk_id: str, text: str, stage: str = "transform") -> Chunk:
    return Chunk(
        chunk_id=chunk_id, run_id="r", stage=stage, status="failed",
        start_line=1, end_line=1, text=text,
    )


class CountingEmbedder:
    """Wrap an embedder and count texts actually embedded."""

    def __init__(self, inner: HashingEmbedder) -> None:
        self.inner = inner
        self.model = inner.model
        self.calls: list[list[str]] = []

    def embed_texts(self, texts):
        self.calls.append(list(texts))
        return self.inner.embed_texts(texts)

    def embed_query(self, text):
        return self.inner.embed_query(text)

    @property
    def text_count(self) -> int:
        return sum(len(c) for c in self.calls)


# ---------------------------------------------------------------- embedders


def test_hashing_embedder_is_deterministic_and_normalised() -> None:
    emb = HashingEmbedder(dim=16)
    out = emb.embed_texts(["alpha", "beta", "alpha"])
    assert out.shape == (3, 16)
    assert out.dtype == np.float32
    assert np.allclose(out[0], out[2])
    assert not np.allclose(out[0], out[1])
    assert np.allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-5)
    assert np.allclose(emb.embed_query("alpha"), out[0])
    assert emb.embed_texts([]).shape == (0, 16)
    assert emb.model == "hashing-16"


def test_hashing_embedder_supports_large_dims_and_rejects_zero() -> None:
    emb = HashingEmbedder(dim=64)
    assert emb.embed_query("x").shape == (64,)
    with pytest.raises(ValueError):
        HashingEmbedder(dim=0)


def test_content_hash_stability() -> None:
    assert content_hash("abc") == content_hash("abc")
    assert content_hash("abc") != content_hash("abd")
    assert len(content_hash("abc")) == 64


def test_gemini_embedder_batches_and_parses_values() -> None:
    calls: list[tuple[str, list[str]]] = []

    class FakeModels:
        def embed_content(self, model, contents):
            calls.append((model, list(contents)))
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[float(len(t)), 1.0]) for t in contents]
            )

    fake_client = SimpleNamespace(models=FakeModels())
    emb = GeminiEmbedder(api_key="test-key", model="gemini-embedding-001", batch_size=2,
                         client=fake_client)
    vectors = emb.embed_texts(["a", "bb", "ccc", "dddd", "eeeee"])
    assert vectors.shape == (5, 2)
    assert [len(c[1]) for c in calls] == [2, 2, 1]
    assert all(c[0] == "gemini-embedding-001" for c in calls)
    assert vectors[:, 0].tolist() == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert np.allclose(emb.embed_query("zz"), np.array([2.0, 1.0], dtype=np.float32))
    assert emb.embed_texts([]).shape == (0, 0)


def test_gemini_embedder_requires_key_without_injected_client() -> None:
    emb = GeminiEmbedder(api_key=None, model="gemini-embedding-001")
    emb.api_key = None
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        emb.embed_texts(["x"])


def test_embed_cache_persists_vectors(tmp_path: Path) -> None:
    path = tmp_path / "cache.json"
    cache = EmbedCache(path)
    assert len(cache) == 0
    cache.put(content_hash("a"), [0.1, 0.2])
    cache.put(content_hash("b"), [0.3, 0.4])
    cache.save()
    reloaded = EmbedCache(path)
    assert len(reloaded) == 2
    assert np.allclose(reloaded.get(content_hash("a")), [0.1, 0.2])
    assert content_hash("zzz") not in reloaded
    assert reloaded.get(content_hash("zzz")) is None
    data = json.loads(path.read_text())
    assert data["version"] == 1 and len(data["vectors"]) == 2


def test_caching_embedder_embeds_only_misses_and_keeps_order(tmp_path: Path) -> None:
    counting = CountingEmbedder(HashingEmbedder())
    caching = CachingEmbedder(counting, EmbedCache(tmp_path / "cache.json"))
    texts = ["one", "two", "one", "three"]
    first = caching.embed_texts(texts)
    assert counting.text_count == 3  # duplicate "one" embedded once
    assert first.shape == (4, 16)
    assert np.allclose(first[0], first[2])

    second = caching.embed_texts(["two", "one"])
    assert counting.text_count == 3  # all cache hits
    assert np.allclose(second[0], first[1])
    assert np.allclose(second[1], first[0])
    assert caching.model == "hashing-16"
    assert caching.embed_texts([]).shape == (0, 0)

    caching.flush()
    reloaded = CachingEmbedder(CountingEmbedder(HashingEmbedder()), EmbedCache(tmp_path / "cache.json"))
    out = reloaded.embed_texts(["one", "two", "three"])
    assert reloaded.embed_calls == 0
    assert np.allclose(out[0], first[0])


# ------------------------------------------------------------------- store


def test_store_add_normalises_and_searches_by_cosine() -> None:
    st = VectorStore()
    st.add([_chunk("a", "x"), _chunk("b", "y")], np.array([[3.0, 4.0], [1.0, 0.0]]))
    assert len(st) == 2 and st.dim == 2
    assert np.allclose(np.linalg.norm(st.vectors, axis=1), 1.0)
    hits = st.search_vector(np.array([3.0, 4.0]), k=2)
    assert [h.chunk.chunk_id for h in hits] == ["a", "b"]
    assert hits[0].score == pytest.approx(1.0, abs=1e-6)
    assert hits[1].score == pytest.approx(0.6, abs=1e-6)
    assert st.search_vector(np.array([1.0, 0.0]), k=0) == []


def test_store_search_is_tie_break_deterministic_and_filterable() -> None:
    st = VectorStore()
    chunks = [_chunk("b:1", "same"), _chunk("a:1", "same"), _chunk("c:1", "other", "load")]
    vecs = np.array([[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
    st.add(chunks, vecs)
    hits = st.search_vector(np.array([1.0, 0.0]), k=3)
    assert [h.chunk.chunk_id for h in hits] == ["a:1", "b:1", "c:1"]  # equal scores: id order
    assert [h.chunk.chunk_id for h in st.search_vector(np.array([1.0, 0.0]), k=5, stage="load")] == ["c:1"]
    with pytest.raises(ValueError):
        st.search_vector(np.array([1.0, 0.0, 0.0]))


def test_store_build_search_and_persist_round_trip(tmp_path: Path, runs_dir: Path) -> None:
    chunks = chunker.chunk_run(parser.load_run(runs_dir / "real_fail_run"))
    emb = HashingEmbedder(dim=32)
    st = VectorStore()
    assert st.build(chunks, emb) == len(chunks)
    assert st.model == "hashing-32"
    assert len(st) == len(chunks) and st.dim == 32
    assert sum(st.stage_counts().values()) == len(chunks)

    target = tmp_path / "_index"
    st.save(target)
    meta = json.loads((target / "meta.json").read_text())
    assert meta == {"version": 1, "model": "hashing-32", "dim": 32, "count": len(chunks),
                    "normalized": True}
    assert (target / "chunks.jsonl").read_text().strip().count("\n") + 1 == len(chunks)
    assert np.load(target / "vectors.npy").shape == (len(chunks), 32)

    reloaded = VectorStore.load(target)
    assert reloaded.chunks == st.chunks
    assert np.allclose(reloaded.vectors, st.vectors)
    assert reloaded.model == "hashing-32"

    text = next(c for c in chunks if "ValueError: general_names" in c.text).text
    hits_before = st.search_text(text, emb, k=3)
    hits_after = reloaded.search_text(text, emb, k=3)
    assert [h.chunk.chunk_id for h in hits_before] == [h.chunk.chunk_id for h in hits_after]
    assert hits_before[0].score == pytest.approx(1.0, abs=1e-6)
    assert "ValueError" in hits_before[0].chunk.text


def test_store_build_with_caching_embedder_reuses_cache(tmp_path: Path, runs_dir: Path) -> None:
    chunks = chunker.chunk_run(parser.load_run(runs_dir / "oom_run"))
    cache_path = tmp_path / "embed_cache.json"
    counting = CountingEmbedder(HashingEmbedder())
    first = CachingEmbedder(counting, EmbedCache(cache_path))
    VectorStore().build(chunks, first)
    first.flush()
    texts_first = counting.text_count
    assert texts_first == len({c.text for c in chunks})

    counting2 = CountingEmbedder(HashingEmbedder())
    second = CachingEmbedder(counting2, EmbedCache(cache_path))
    st2 = VectorStore()
    st2.build(chunks, second)
    assert counting2.text_count == 0  # everything came from the cache
    assert len(st2) == len(chunks)


def test_store_empty_and_errors(tmp_path: Path) -> None:
    st = VectorStore()
    assert st.build([], HashingEmbedder()) == 0
    assert st.search_vector(np.array([1.0])) == []
    st.add([_chunk("a", "x")], np.array([[1.0, 0.0]]))
    with pytest.raises(ValueError):
        st.add([_chunk("b", "y")], np.array([[1.0, 0.0, 0.0]]))
    with pytest.raises(ValueError):
        st.add([_chunk("b", "y")], np.array([[1.0, 0.0], [1.0, 1.0]]))
    with pytest.raises(FileNotFoundError):
        VectorStore.load(tmp_path / "missing")
    st.save(tmp_path / "ok")
    (tmp_path / "ok" / "meta.json").write_text(json.dumps({"version": 99, "count": 1}))
    with pytest.raises(ValueError, match="unsupported index version"):
        VectorStore.load(tmp_path / "ok")


def test_store_load_detects_corruption(tmp_path: Path) -> None:
    st = VectorStore()
    st.add([_chunk("a", "x"), _chunk("b", "y")], np.array([[1.0, 0.0], [0.0, 1.0]]))
    st.save(tmp_path / "idx")
    (tmp_path / "idx" / "vectors.npy").write_bytes(b"")
    with pytest.raises(ValueError, match="corrupt index"):
        VectorStore.load(tmp_path / "idx")


def test_make_embedder_uses_settings_cache_path(tmp_path: Path) -> None:
    class S:
        gemini_api_key = "k"
        embed_model = "gemini-embedding-001"
        index_dir = tmp_path

    emb = embed.make_embedder(S(), cache_path=tmp_path / "embed_cache.json")
    assert isinstance(emb, CachingEmbedder)
    assert isinstance(emb.inner, GeminiEmbedder)
    assert emb.model == "gemini-embedding-001"
    assert emb.cache.path == tmp_path / "embed_cache.json"


@pytest.mark.skipif(
    os.environ.get("INFRAMIND_LIVE_GEMINI") != "1",
    reason="live Gemini smoke runs only with INFRAMIND_LIVE_GEMINI=1",
)
def test_live_gemini_embedding_smoke() -> None:
    emb = GeminiEmbedder()
    vectors = emb.embed_texts(["pipeline out of memory", "tests passed"])
    assert vectors.shape[0] == 2 and vectors.shape[1] > 100


def test_caching_embedder_persists_across_restarts_without_manual_flush(tmp_path: Path) -> None:
    cache_path = tmp_path / "embed_cache.json"
    inner1 = CountingEmbedder(HashingEmbedder(dim=8))
    first = CachingEmbedder(inner1, EmbedCache(cache_path))
    vec1 = first.embed_texts(["ERROR MemoryError: OOM"])
    assert inner1.calls == [["ERROR MemoryError: OOM"]]
    assert cache_path.is_file()

    # Simulate a fresh process/session restart (no manual flush() was called).
    inner2 = CountingEmbedder(HashingEmbedder(dim=8))
    second = CachingEmbedder(inner2, EmbedCache(cache_path))
    vec2 = second.embed_texts(["ERROR MemoryError: OOM"])
    assert inner2.calls == []
    assert np.allclose(vec1, vec2)
