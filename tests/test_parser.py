"""Tests for bundle parsing (app/parser.py) and first-failure detection (app/stages.py)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app import parser, stages
from app.models import RunBundle
from app.parser import ParsedRun
from lab import gen_runs, real_adapter

# run_id -> (first failing stage, status) ; None = clean run
EXPECTED_FAILURES: dict[str, tuple[str, str] | None] = {
    "good_run": None,
    "schema_drift_run": ("validate", "failed"),
    "oom_run": ("transform", "failed"),
    "stall_run": ("load", "stalled"),
    "auth_run": ("load", "failed"),
    "version_run": ("transform", "failed"),
    "missing_evidence_run": ("transform", "failed"),
    "real_good_run": None,
    "real_fail_run": ("Run tests", "failed"),
}


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


def test_good_run_loads_completely(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "good_run")
    assert parsed.run_id == "good_run"
    assert parsed.stage_names == gen_runs.STAGE_ORDER
    assert set(parsed.metrics) == set(gen_runs.STAGE_ORDER)
    assert parsed.metrics["transform"].mem_mb == 2150.6
    for stage in parsed.stage_names:
        log_path = parsed.log_files[stage]
        assert log_path is not None and log_path.is_file()
        assert len(parsed.lines(stage)) == len(log_path.read_text().splitlines())
        assert all(line.level == "INFO" for line in parsed.lines(stage))
    assert stages.build_stage_table(parsed)[0].log_file == "logs/ingest.log"


def test_load_run_by_id_uses_runs_dir(runs_dir: Path) -> None:
    parsed = parser.load_run_by_id("oom_run", runs_dir)
    assert parsed.run_id == "oom_run"


def test_missing_bundle_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        parser.load_run(tmp_path / "nope")


@pytest.mark.parametrize("run_id", sorted(EXPECTED_FAILURES))
def test_first_failure_matches_expected(runs_dir: Path, run_id: str) -> None:
    parsed = parser.load_run(runs_dir / run_id)
    table = stages.build_stage_table(parsed)
    found = stages.find_first_failure(table, parsed)
    expected = EXPECTED_FAILURES[run_id]
    if expected is None:
        assert found is None
        assert all(row.effective_status == "success" for row in table)
    else:
        assert found is not None
        assert (found.stage, found.status) == expected
        assert stages.failing_stage_name(table) == expected[0]


@pytest.mark.parametrize("run_id", sorted(EXPECTED_FAILURES))
def test_stages_after_failure_become_effectively_skipped(runs_dir: Path, run_id: str) -> None:
    parsed = parser.load_run(runs_dir / run_id)
    table = stages.build_stage_table(parsed)
    first_bad = next((i for i, row in enumerate(table) if row.is_failure_point), None)
    if first_bad is None:
        assert all(row.effective_status == row.status for row in table)
        return
    for row in table[:first_bad]:
        assert row.effective_status == "success"
    for row in table[first_bad + 1 :]:
        assert row.effective_status == "skipped"
        assert not row.is_failure_point


@pytest.mark.parametrize("run_id", sorted(EXPECTED_FAILURES))
def test_dependency_order_is_valid(runs_dir: Path, run_id: str) -> None:
    parsed = parser.load_run(runs_dir / run_id)
    assert stages.check_dependency_order(stages.build_stage_table(parsed)) == []


def test_failed_and_stalled_are_distinguished(runs_dir: Path) -> None:
    stalled = stages.find_first_failure(
        stages.build_stage_table(parser.load_run(runs_dir / "stall_run")),
        parser.load_run(runs_dir / "stall_run"),
    )
    failed = stages.find_first_failure(
        stages.build_stage_table(parser.load_run(runs_dir / "auth_run")),
        parser.load_run(runs_dir / "auth_run"),
    )
    assert stalled is not None and stalled.status == "stalled"
    assert stalled.error is not None and "lock on table orders" in stalled.error
    assert failed is not None and failed.status == "failed"


def test_error_line_and_level_counts_for_oom(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "oom_run")
    table = stages.build_stage_table(parsed)
    transform = next(row for row in table if row.name == "transform")
    assert transform.log_lines == 5
    assert (transform.log_errors, transform.log_warnings) == (2, 1)
    failure = stages.find_first_failure(table, parsed)
    assert failure is not None
    assert failure.last_error_line == "process killed by the kernel OOM killer: exit code 137"
    assert parsed.level_counts("transform")["INFO"] == 2
    assert parsed.error_lines("transform")[0].message.startswith("MemoryError")


def test_skipped_stage_metrics_are_none(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "oom_run")
    assert parsed.metrics["transform"].rows is None
    assert parsed.metrics["load"].cpu_pct is None
    assert parsed.metrics["load"].mem_mb is None
    assert parsed.metrics["load"].rows is None


def test_real_run_uses_explicit_log_file(runs_dir: Path) -> None:
    parsed = parser.load_run(runs_dir / "real_fail_run")
    table = stages.build_stage_table(parsed)
    run_tests = next(row for row in table if row.name == "Run tests")
    assert run_tests.log_file == "logs/04_run_tests.log"
    assert run_tests.log_errors >= 1
    failure = stages.find_first_failure(table, parsed)
    assert failure is not None
    assert failure.last_error_line == "Process completed with exit code 2."
    skipped = [row for row in table if row.effective_status == "skipped"]
    assert [row.name for row in skipped] == [
        "Post Set up Python 3.10",
        "Post Run actions/checkout@9c091bb21b7c1c1d1991bb908d89e4e9dddfe3e0",
        "Complete job",
    ]
    assert stages.build_stage_table(parsed)[4].log_lines > 50


def test_missing_logs_do_not_crash(tmp_path: Path, runs_dir: Path) -> None:
    bundle_dir = tmp_path / "oom_no_logs"
    bundle_dir.mkdir()
    shutil.copy(runs_dir / "oom_run" / "run.json", bundle_dir / "run.json")
    parsed = parser.load_run(bundle_dir)
    table = stages.build_stage_table(parsed)
    assert all(row.log_lines == 0 for row in table)
    found = stages.find_first_failure(table, parsed)
    assert found is not None and found.stage == "transform"
    assert found.last_error_line == "transform failed: process killed, exit code 137 (out of memory)"


def test_parse_log_text_handles_loose_lines() -> None:
    text = (
        "2026-01-15T02:00:01.000Z INFO  started\n"
        "2026-01-15T02:00:02.000Z WARNING watch out\n"
        "2026-01-15T02:00:03.000Z CRITICAL boom\n"
        "plain line without timestamp\n"
        "\n"
    )
    lines = parser.parse_log_text(text)
    assert [(l.line_no, l.level) for l in lines] == [
        (1, "INFO"),
        (2, "WARN"),
        (3, "ERROR"),
        (4, "UNKNOWN"),
    ]
    assert lines[0].ts is not None and lines[0].ts.year == 2026
    assert lines[3].ts is None and lines[3].message == "plain line without timestamp"


def test_parse_log_text_line_numbers_are_one_based_and_complete() -> None:
    lines = parser.parse_log_text("a\n\nb\n")
    assert [(l.line_no, l.message) for l in lines] == [(1, "a"), (3, "b")]


def test_dependency_order_check_flags_reversed_deps() -> None:
    bundle = RunBundle.model_validate(
        {
            "run_id": "bad_order",
            "stages": [
                {"name": "transform", "deps": ["validate"], "status": "success"},
                {"name": "validate", "deps": ["ingest"], "status": "success"},
                {"name": "ingest", "deps": [], "status": "success"},
            ],
        }
    )
    parsed = ParsedRun(run_id="bad_order", run_dir=Path("."), bundle=bundle)
    problems = stages.check_dependency_order(stages.build_stage_table(parsed))
    assert any("transform" in p and "validate" in p for p in problems)
    assert any("validate" in p and "ingest" in p for p in problems)
