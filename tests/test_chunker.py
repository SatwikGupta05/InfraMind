"""Tests for log chunking with metadata (app/chunker.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import chunker, parser
from app.chunker import chunk_run, chunk_stage_log
from app.parser import LogLine
from lab import gen_runs, real_adapter


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


def _line(line_no: int, level: str = "INFO", message: str = "msg") -> LogLine:
    return LogLine(line_no=line_no, ts=None, level=level, message=message, raw=f"{level} {message}")


def test_good_run_chunks_carry_metadata(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "good_run")
    chunks = chunk_run(parsed)
    by_stage = {c.stage: c for c in chunks}
    assert set(by_stage) == set(gen_runs.STAGE_ORDER)
    ingest = by_stage["ingest"]
    assert ingest.run_id == "good_run"
    assert ingest.status == "success"
    assert (ingest.start_line, ingest.end_line) == (1, 3)
    assert ingest.level_counts == {"INFO": 3}
    assert ingest.log_file == "logs/ingest.log"
    assert ingest.chunk_id == "good_run:ingest:1-3"
    assert ingest.ts_start is not None and ingest.ts_end is not None
    assert ingest.ts_start <= ingest.ts_end
    assert ingest.text.splitlines() == [l.raw for l in parsed.lines("ingest")]


def test_oom_transform_chunk_level_counts_and_status(runs_dir: Path) -> None:
    chunks = chunk_run(parser.load_run(runs_dir / "oom_run"))
    transform = next(c for c in chunks if c.stage == "transform")
    assert transform.status == "failed"
    assert transform.level_counts == {"INFO": 2, "WARN": 1, "ERROR": 2}
    assert (transform.start_line, transform.end_line) == (1, 5)
    assert "exit code 137" in transform.text
    assert transform.ts_end > transform.ts_start


def test_skipped_stage_chunks_keep_effective_status(runs_dir: Path) -> None:
    chunks = chunk_run(parser.load_run(runs_dir / "oom_run"))
    load = next(c for c in chunks if c.stage == "load")
    assert load.status == "skipped"
    assert "skipped: upstream stage 'transform'" in load.text


def test_real_run_tests_chunked_into_windows(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "real_fail_run")
    chunks = chunk_run(parsed, max_lines=20)
    run_tests_lines = len(parsed.lines("Run tests"))
    run_tests_chunks = [c for c in chunks if c.stage == "Run tests"]
    assert len(run_tests_chunks) == (run_tests_lines + 19) // 20
    assert run_tests_chunks[0].start_line == 1
    assert run_tests_chunks[-1].end_line == run_tests_lines
    for first, second in zip(run_tests_chunks, run_tests_chunks[1:]):
        assert second.start_line == first.end_line + 1
    for chunk in run_tests_chunks:
        assert chunk.line_count <= 20
        assert sum(chunk.level_counts.values()) == chunk.line_count
        assert chunk.status == "failed"
        assert chunk.log_file == "logs/04_run_tests.log"
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_error_line_is_reachable_in_a_chunk(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "real_fail_run")
    chunks = chunk_run(parsed, max_lines=20)
    hits = [c for c in chunks if "ValueError: general_names must be a non-empty list" in c.text]
    assert len(hits) >= 1
    # the traceback chunk and the summary chunk both mention it; pick the one with the summary
    summary = [c for c in hits if "short test summary info" in c.text]
    assert len(summary) == 1
    chunk = summary[0]
    assert chunk.stage == "Run tests"
    assert "ERROR tests/test_requests.py::TestRequests::test_https_warnings" in chunk.text
    assert chunk.numbered_text().splitlines()[0].startswith(f"{chunk.start_line:>4}| ")


def test_overlap_windows_are_contiguous_with_overlap() -> None:
    lines = [_line(i, message=f"line {i}") for i in range(1, 13)]
    chunks = chunk_stage_log(lines, run_id="r", stage="s", status="failed", max_lines=5, overlap=2)
    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 5), (4, 8), (7, 11), (10, 12)]
    assert [c.chunk_id for c in chunks] == ["r:s:1-5", "r:s:4-8", "r:s:7-11", "r:s:10-12"]
    assert sum(c.level_counts["INFO"] for c in chunks) == 5 + 5 + 5 + 3


def test_overlap_is_clamped_and_small_logs_make_one_chunk() -> None:
    lines = [_line(i) for i in range(1, 4)]
    chunks = chunk_stage_log(lines, run_id="r", stage="s", status="success", max_lines=10, overlap=99)
    assert len(chunks) == 1
    assert (chunks[0].start_line, chunks[0].end_line) == (1, 3)
    assert chunk_stage_log([], run_id="r", stage="s", status="success") == []


def test_chunk_without_timestamps_has_none_span() -> None:
    chunks = chunk_stage_log([_line(1), _line(2)], run_id="r", stage="s", status="success")
    assert chunks[0].ts_start is None and chunks[0].ts_end is None


def test_auth_run_chunks_are_redacted_but_line_numbers_preserved(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "auth_run")
    chunks = chunk_run(parsed)
    load = next(c for c in chunks if c.stage == "load")
    assert "hunter2" not in load.text
    assert "postgresql://loader:[REDACTED]@db.internal:5432/orders" in load.text
    assert (load.start_line, load.end_line) == (1, 3)
    assert "HTTP 401 Unauthorized" in load.text


def test_all_runs_chunk_cleanly(runs_dir: Path) -> None:
    total = 0
    for run_id in ("good_run", "schema_drift_run", "oom_run", "stall_run", "auth_run",
                   "version_run", "missing_evidence_run", "real_good_run", "real_fail_run"):
        parsed = parser.load_run(runs_dir / run_id)
        chunks = chunk_run(parsed, max_lines=20)
        total += len(chunks)
        ids = [c.chunk_id for c in chunks]
        assert len(ids) == len(set(ids)), run_id
        for chunk in chunks:
            assert chunk.run_id == run_id
            assert 1 <= chunk.start_line <= chunk.end_line
            assert chunk.text.strip()
            assert sum(chunk.level_counts.values()) <= chunk.line_count
            expected_lines = parsed.lines(chunk.stage)
            assert chunk.end_line <= len(expected_lines)
            assert chunk.start_line == expected_lines[chunk.start_line - 1].line_no
    assert total > 20


def test_chunking_is_deterministic(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "real_fail_run")
    assert chunk_run(parsed) == chunk_run(parsed)


def test_bundle_without_logs_yields_no_chunks(tmp_path: Path, runs_dir: Path) -> None:
    import shutil

    target = tmp_path / "oom_no_logs"
    target.mkdir()
    shutil.copy(runs_dir / "oom_run" / "run.json", target / "run.json")
    assert chunk_run(parser.load_run(target)) == []


def test_chunk_id_for_matches_chunk_id(runs_dir: Path) -> None:
    chunks = chunk_run(parser.load_run(runs_dir / "good_run"))
    assert all(chunker.chunk_id_for(c) == c.chunk_id for c in chunks)
