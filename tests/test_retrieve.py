"""Tests for hybrid BM25 + dense retrieval (app/retrieve.py)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app import chunker, parser, retrieve
from app.chunker import Chunk
from app.embed import HashingEmbedder
from app.retrieve import HybridIndex, rrf_fuse, tokenize
from app.store import SearchHit
from lab import gen_runs, real_adapter

ALL_RUNS = [
    "good_run",
    "schema_drift_run",
    "oom_run",
    "stall_run",
    "auth_run",
    "version_run",
    "missing_evidence_run",
    "real_good_run",
    "real_fail_run",
]


class BagEmbedder:
    """Semantic-ish fake: unit vector of summed hashed tokens (overlap = similarity)."""

    def __init__(self, dim: int = 64) -> None:
        self.dim = dim
        self.model = f"bag-{dim}"
        self._tok = HashingEmbedder(dim=dim)

    def _embed(self, text: str) -> np.ndarray:
        tokens = tokenize(text)
        if not tokens:
            return np.zeros(self.dim, dtype=np.float32)
        vec = sum(self._tok.embed_query(token) for token in tokens)
        norm = float(np.linalg.norm(vec))
        return (vec / norm).astype(np.float32) if norm else vec.astype(np.float32)

    def embed_texts(self, texts):
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.stack([self._embed(t) for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed(text)


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


@pytest.fixture(scope="module")
def chunks_by_run(runs_dir: Path) -> dict[str, list[Chunk]]:
    return {run_id: chunker.chunk_run(parser.load_run(runs_dir / run_id)) for run_id in ALL_RUNS}


def _hit(chunk_id: str) -> SearchHit:
    return SearchHit(
        chunk=Chunk(chunk_id=chunk_id, run_id="r", stage="s", status="failed",
                    start_line=1, end_line=1, text=chunk_id),
        score=1.0,
    )


def test_tokenize_keeps_identifiers() -> None:
    assert tokenize("missing columns ['price']") == ["missing", "columns", "price"]
    assert tokenize("exit code 137") == ["exit", "code", "137"]
    assert tokenize("HTTP 401 Unauthorized") == ["http", "401", "unauthorized"]
    assert tokenize("   ") == []


def test_rrf_fuse_scores_and_order() -> None:
    fused = rrf_fuse([_hit("A"), _hit("B")], [_hit("B"), _hit("C")], k=10, rrf_k=60)
    assert [h.chunk.chunk_id for h in fused] == ["B", "A", "C"]
    scores = {h.chunk.chunk_id: h.score for h in fused}
    assert scores["B"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["A"] == pytest.approx(1 / 61)
    assert scores["C"] == pytest.approx(1 / 62)
    b = fused[0]
    assert (b.bm25_rank, b.dense_rank) == (2, 1)
    assert fused[1].dense_rank is None and fused[2].bm25_rank is None


def test_rrf_tie_prefers_keyword_match() -> None:
    # BM25 top-1 and dense top-1 are different chunks with the same fused score:
    # the keyword (BM25) candidate wins the tie.
    fused = rrf_fuse([_hit("zzz")], [_hit("aaa")], k=2, rrf_k=60)
    assert [h.chunk.chunk_id for h in fused] == ["zzz", "aaa"]
    assert fused[0].bm25_rank == 1 and fused[1].dense_rank == 1
    assert fused[0].score == pytest.approx(fused[1].score)


def test_rrf_fuse_weights_and_limits() -> None:
    fused = rrf_fuse([_hit("A")], [_hit("B")], k=1, rrf_k=10, bm25_weight=3.0, dense_weight=1.0)
    assert len(fused) == 1 and fused[0].chunk.chunk_id == "A"
    assert fused[0].score == pytest.approx(3 / 11)
    assert rrf_fuse([], []) == []
    assert rrf_fuse([_hit("A")], [], k=0) == []


@pytest.mark.parametrize(
    "run_id,query,expected_stage,expected_text",
    [
        ("schema_drift_run", "missing columns ['price']", "validate", "missing columns ['price']"),
        ("oom_run", "exit code 137", "transform", "exit code 137"),
        ("oom_run", "137", "transform", "137"),
        ("stall_run", "lock on table orders", "load", "lock on table orders"),
        ("auth_run", "401", "load", "401"),
        ("auth_run", "password authentication failed", "load", "password authentication failed"),
        ("version_run", "chunksize", "transform", "chunksize"),
        ("version_run", "3.0.0", "transform", "3.0.0"),
        ("real_fail_run", "ValueError general_names must be a non-empty list", "Run tests",
         "general_names"),
        ("real_fail_run", "exit code 2", "Run tests", "exit code 2"),
        ("real_good_run", "619 passed", "Run tests", "619 passed"),
    ],
)
def test_bm25_finds_exact_identifiers(
    chunks_by_run: dict[str, list[Chunk]],
    run_id: str,
    query: str,
    expected_stage: str,
    expected_text: str,
) -> None:
    index = HybridIndex(chunks_by_run[run_id])  # keyword-only: no embedder
    hits = index.bm25_search(query, k=5)
    assert hits, f"no BM25 hits for {query!r}"
    assert hits[0].chunk.stage == expected_stage
    assert expected_text in hits[0].chunk.text
    assert hits[0].score > 0


def test_dense_search_uses_bag_embedder(chunks_by_run: dict[str, list[Chunk]]) -> None:
    index = HybridIndex.from_chunks(chunks_by_run["stall_run"], BagEmbedder())
    hits = index.dense_search("waiting for lock on table orders", k=3)
    assert hits[0].chunk.stage == "load"
    assert "waiting for lock" in hits[0].chunk.text
    assert 0.0 < hits[0].score <= 1.0
    assert index.dense_search("lock", k=3, embedder=BagEmbedder()) != []


def test_hybrid_search_fuses_both_lists(chunks_by_run: dict[str, list[Chunk]]) -> None:
    index = HybridIndex.from_chunks(chunks_by_run["stall_run"], BagEmbedder())
    hits = index.hybrid_search("waiting for lock on table orders", k=3)
    top = hits[0]
    assert top.chunk.stage == "load"
    assert top.bm25_rank == 1 and top.dense_rank == 1
    assert top.score == pytest.approx(2 / 61)
    assert top.bm25_score is not None and top.dense_score is not None
    assert len({h.chunk.chunk_id for h in hits}) == len(hits)


def test_hybrid_without_embedder_is_bm25_only(chunks_by_run: dict[str, list[Chunk]]) -> None:
    index = HybridIndex.from_chunks(chunks_by_run["oom_run"], embedder=None)
    assert index.store is None
    hits = index.hybrid_search("exit code 137", k=3)
    assert hits[0].chunk.stage == "transform"
    assert hits[0].bm25_rank == 1 and hits[0].dense_rank is None
    assert index.dense_search("anything") == []


def test_empty_and_punctuation_queries_return_nothing(chunks_by_run: dict[str, list[Chunk]]) -> None:
    index = HybridIndex.from_chunks(chunks_by_run["good_run"], BagEmbedder())
    assert index.bm25_search("") == []
    assert index.bm25_search("   ") == []
    assert index.bm25_search("???") == []
    assert index.hybrid_search("", k=5) == []
    assert index.hybrid_search("exit 137", k=0) == []
    assert HybridIndex([]).hybrid_search("exit 137") == []


def test_non_positive_bm25_scores_are_not_hits() -> None:
    def chunk(cid: str, text: str) -> Chunk:
        return Chunk(chunk_id=cid, run_id="r", stage="s", status="failed",
                     start_line=1, end_line=1, text=text)

    # "alpha" appears in every chunk -> BM25 IDF <= 0 -> not a keyword hit
    index = HybridIndex([chunk("a", "alpha one"), chunk("b", "alpha two"), chunk("c", "alpha three")])
    assert index.bm25_search("alpha") == []
    assert index.bm25_search("one")[0].chunk.chunk_id == "a"


def test_stage_filter_and_k_limit(chunks_by_run: dict[str, list[Chunk]]) -> None:
    index = HybridIndex.from_chunks(chunks_by_run["real_fail_run"], BagEmbedder())
    only_tests = index.bm25_search("tests", k=10, stage="Run tests")
    assert only_tests and all(h.chunk.stage == "Run tests" for h in only_tests)
    hybrid = index.hybrid_search("tests", k=10, stage="Install dependencies")
    assert all(h.chunk.stage == "Install dependencies" for h in hybrid)
    assert len(index.hybrid_search("test", k=1, pool=5)) == 1


def test_pool_controls_candidate_depth(chunks_by_run: dict[str, list[Chunk]]) -> None:
    index = HybridIndex.from_chunks(chunks_by_run["real_fail_run"], BagEmbedder())
    shallow = index.hybrid_search("the", k=10, pool=1)
    deep = index.hybrid_search("the", k=10, pool=10)
    assert len(shallow) <= 2  # at most one BM25 + one dense candidate
    assert len(deep) >= len(shallow)


def test_tie_break_is_deterministic_by_chunk_id() -> None:
    def chunk(cid: str, text: str = "same words here") -> Chunk:
        return Chunk(chunk_id=cid, run_id="r", stage="s", status="failed",
                     start_line=1, end_line=1, text=text)

    # "words" appears in 2 of 5 chunks -> positive IDF -> hits; equal scores -> id order
    index = HybridIndex(
        [
            chunk("b:1"),
            chunk("a:1"),
            chunk("c:1", "alpha filler text"),
            chunk("d:1", "beta other stuff"),
            chunk("e:1", "gamma more content"),
        ]
    )
    hits = index.bm25_search("words")
    assert [h.chunk.chunk_id for h in hits] == ["a:1", "b:1"]
    assert hits[0].score == pytest.approx(hits[1].score)


def test_hybrid_index_save_load_round_trip(
    tmp_path: Path, chunks_by_run: dict[str, list[Chunk]]
) -> None:
    emb = BagEmbedder()
    index = HybridIndex.from_chunks(chunks_by_run["real_fail_run"], emb)
    before = [h.chunk.chunk_id for h in index.hybrid_search("general_names", k=5)]
    target = index.save(tmp_path / "_index")
    loaded = HybridIndex.load(target, BagEmbedder())
    after = [h.chunk.chunk_id for h in loaded.hybrid_search("general_names", k=5)]
    assert before == after and before
    assert len(loaded) == len(index)
    assert loaded.chunk_by_id(before[0]) is not None
    with pytest.raises(ValueError, match="nothing to save"):
        HybridIndex(chunks_by_run["good_run"]).save(tmp_path / "x")
