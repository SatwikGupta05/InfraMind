"""Tests for the real-log fixture (lab/real/raw + lab/real_adapter.py)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from app.models import MetricRow, RunBundle
from lab import fetch_real, real_adapter

RAW_DIR = real_adapter.DEFAULT_RAW_DIR


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("real_runs")
    real_adapter.generate_all(RAW_DIR, target)
    return target


def _load(runs_dir: Path, run_id: str) -> RunBundle:
    return RunBundle.model_validate(json.loads((runs_dir / run_id / "run.json").read_text()))


def test_committed_fixture_is_complete() -> None:
    assert fetch_real.check() == []
    manifest = json.loads((RAW_DIR.parent / "manifest.json").read_text())
    assert manifest["repo"] == "psf/requests"
    assert manifest["failed"]["job_id"] == 146814255161
    assert manifest["baseline"]["job_id"] == 125416920668


def test_generates_two_real_bundles(runs_dir: Path) -> None:
    dirs = sorted(p.name for p in runs_dir.iterdir() if p.is_dir())
    assert dirs == ["real_fail_run", "real_good_run"]


def test_bundles_parse_and_stage_logs_exist(runs_dir: Path) -> None:
    for run_id in ("real_good_run", "real_fail_run"):
        bundle = _load(runs_dir, run_id)
        assert bundle.pipeline == "github_actions:psf/requests:Tests:urllib3 1.x"
        assert bundle.config["repo"] == "psf/requests"
        assert len(bundle.stages) == 8
        for stage in bundle.stages:
            log_file = stage.model_extra.get("log_file")
            assert log_file and log_file.startswith("logs/")
            path = runs_dir / run_id / log_file
            assert path.is_file(), f"{run_id} missing {log_file}"
            assert path.read_text().strip(), f"{run_id} {log_file} empty"
            assert isinstance(stage.model_extra.get("log_file"), str)


def test_stage_deps_form_a_chain(runs_dir: Path) -> None:
    for run_id in ("real_good_run", "real_fail_run"):
        bundle = _load(runs_dir, run_id)
        previous = None
        for stage in bundle.stages:
            assert stage.deps == ([previous] if previous else [])
            previous = stage.name


def test_failed_run_has_one_failed_stage_and_a_skip(runs_dir: Path) -> None:
    bundle = _load(runs_dir, "real_fail_run")
    assert bundle.fault_label == "real_dependency_error"
    failed = [s for s in bundle.stages if s.status == "failed"]
    assert [s.name for s in failed] == ["Run tests"]
    assert "exit code 2" in (failed[0].error or "")
    assert any(s.status == "skipped" for s in bundle.stages)
    assert all(s.status == "success" for s in _load(runs_dir, "real_good_run").stages)


def test_real_cause_is_present_in_failing_stage_log(runs_dir: Path) -> None:
    bundle = _load(runs_dir, "real_fail_run")
    run_tests = next(s for s in bundle.stages if s.name == "Run tests")
    log_text = (runs_dir / "real_fail_run" / run_tests.model_extra["log_file"]).read_text()
    assert "ValueError: general_names must be a non-empty list" in log_text
    assert "ERROR Process completed with exit code 2." in log_text
    # group markers and [error] tags are stripped / levelled
    assert "##[" not in log_text
    assert "\x1b[" not in log_text


def test_good_run_log_shows_passing_tests(runs_dir: Path) -> None:
    bundle = _load(runs_dir, "real_good_run")
    run_tests = next(s for s in bundle.stages if s.name == "Run tests")
    log_text = (runs_dir / "real_good_run" / run_tests.model_extra["log_file"]).read_text()
    assert "619 passed" in log_text


def test_baseline_and_failure_share_pipeline_and_tool_versions(runs_dir: Path) -> None:
    good = _load(runs_dir, "real_good_run")
    bad = _load(runs_dir, "real_fail_run")
    assert good.pipeline == bad.pipeline
    assert good.stage_names() == bad.stage_names()
    for g, b in zip(good.stages, bad.stages):
        assert g.tool_version == b.tool_version
    assert bad.config["head_sha"] != good.config["head_sha"]


def test_metrics_csv_has_log_lines_column(runs_dir: Path) -> None:
    with (runs_dir / "real_fail_run" / "metrics.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0].keys()) == ["stage", "cpu_pct", "mem_mb", "rows", "log_lines"]
    by_stage = {r["stage"]: r for r in rows}
    assert int(by_stage["Run tests"]["log_lines"]) > 50
    parsed = MetricRow.model_validate(
        {k: (None if v == "" else v) for k, v in rows[0].items() if k != "log_lines"}
    )
    assert parsed.stage == rows[0]["stage"]
    assert by_stage["Set up job"]["cpu_pct"] == ""


def test_parse_log_handles_markers_ansi_and_bom() -> None:
    text = (
        "\ufeff2026-12-07T16:54:23.6401431Z ##[group]Group title\n"
        "2026-12-07T16:54:23.7000000Z plain info\n"
        "2026-12-07T16:54:24.0000000Z ##[warning]careful\n"
        "2026-12-07T16:54:25.0000000Z \x1b[31m##[error]boom\x1b[0m\n"
        "2026-12-07T16:54:25.1000000Z ##[endgroup]\n"
        "no timestamp line\n"
    )
    lines = real_adapter.parse_log(text)
    assert [(l.level, l.message) for l in lines] == [
        ("INFO", "plain info"),
        ("WARN", "careful"),
        ("ERROR", "boom"),
    ]
    assert lines[0].ts.isoformat().startswith("2026-12-07T16:54:23.700000")


def test_generation_is_deterministic(tmp_path: Path) -> None:
    first = tmp_path / "a"
    second = tmp_path / "b"
    real_adapter.generate_all(RAW_DIR, first)
    real_adapter.generate_all(RAW_DIR, second)
    for run_id in ("real_good_run", "real_fail_run"):
        for path in sorted((first / run_id).rglob("*")):
            if path.is_file():
                rel = path.relative_to(first / run_id)
                assert path.read_bytes() == (second / run_id / rel).read_bytes()


def test_cli_and_check(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert fetch_real.main(["--check"]) == 0
    assert "real-log fixture OK" in capsys.readouterr().out
    assert real_adapter.main(["--raw-dir", str(RAW_DIR), "--runs-dir", str(tmp_path)]) == 0
    assert "generated 2 real-log bundles" in capsys.readouterr().out
