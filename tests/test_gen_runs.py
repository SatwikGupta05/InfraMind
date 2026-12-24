"""Tests for the synthetic run bundle generator (lab/gen_runs.py)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from app.models import MetricRow, RunBundle
from lab import gen_runs

EXPECTED_SCENARIOS = {
    "good_run": (None, None),
    "schema_drift_run": ("schema_drift", "validate"),
    "oom_run": ("oom", "transform"),
    "stall_run": ("stall", "load"),
    "auth_run": ("auth", "load"),
    "version_run": ("version", "transform"),
    "missing_evidence_run": ("missing_evidence", "transform"),
}

EXPECTED_STATUS = {
    "schema_drift_run": "failed",
    "oom_run": "failed",
    "stall_run": "stalled",
    "auth_run": "failed",
    "version_run": "failed",
    "missing_evidence_run": "failed",
}

EXPECTED_EVIDENCE = {
    "schema_drift_run": "missing columns ['price']",
    "oom_run": "exit code 137",
    "stall_run": "waiting for lock on table orders",
    "auth_run": "401 Unauthorized",
    "version_run": "pandas-transform 3.0.0",
}


@pytest.fixture()
def runs_dir(tmp_path: Path) -> Path:
    target = tmp_path / "runs"
    gen_runs.generate_all(target)
    return target


def _load(runs_dir: Path, run_id: str) -> RunBundle:
    return RunBundle.model_validate(json.loads((runs_dir / run_id / "run.json").read_text()))


def test_generates_seven_scenarios(runs_dir: Path) -> None:
    dirs = sorted(p.name for p in runs_dir.iterdir() if p.is_dir())
    assert dirs == sorted(EXPECTED_SCENARIOS)


def test_every_scenario_has_expected_files(runs_dir: Path) -> None:
    for run_id in EXPECTED_SCENARIOS:
        run_dir = runs_dir / run_id
        assert (run_dir / "run.json").is_file()
        assert (run_dir / "metrics.csv").is_file()
        for stage in gen_runs.STAGE_ORDER:
            log_file = run_dir / "logs" / f"{stage}.log"
            assert log_file.is_file(), f"{run_id} missing logs/{stage}.log"
            assert log_file.read_text().strip(), f"{run_id} logs/{stage}.log is empty"


def test_all_bundles_and_metrics_parse(runs_dir: Path) -> None:
    for run_id in EXPECTED_SCENARIOS:
        bundle = _load(runs_dir, run_id)
        assert bundle.run_id == run_id
        assert bundle.stage_names() == gen_runs.STAGE_ORDER
        with (runs_dir / run_id / "metrics.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert [r["stage"] for r in rows] == gen_runs.STAGE_ORDER
        for row in rows:
            parsed = MetricRow.model_validate(
                {k: (None if v == "" else v) for k, v in row.items()}
            )
            assert parsed.stage == row["stage"]


def test_fault_labels_and_statuses(runs_dir: Path) -> None:
    for run_id, (label, bad_stage) in EXPECTED_SCENARIOS.items():
        bundle = _load(runs_dir, run_id)
        assert bundle.fault_label == label
        bad_seen = False
        for stage in bundle.stages:
            if stage.name == bad_stage:
                bad_seen = True
                assert stage.status == EXPECTED_STATUS[run_id]
            elif bad_stage is not None and not bad_seen:
                assert stage.status == "success"
            elif bad_stage is not None and bad_seen:
                assert stage.status == "skipped"


def test_good_run_all_success(runs_dir: Path) -> None:
    bundle = _load(runs_dir, "good_run")
    assert all(stage.status == "success" for stage in bundle.stages)
    assert all(stage.error is None for stage in bundle.stages)


def test_evidence_text_present_in_stage_logs(runs_dir: Path) -> None:
    for run_id, needle in EXPECTED_EVIDENCE.items():
        bundle = _load(runs_dir, run_id)
        bad_stage = next(s for s in bundle.stages if s.status in ("failed", "stalled"))
        log_text = (runs_dir / run_id / "logs" / f"{bad_stage.name}.log").read_text()
        assert needle in log_text, f"{run_id}: {needle!r} not in {bad_stage.name}.log"


def test_skipped_stages_have_blank_metrics(runs_dir: Path) -> None:
    with (runs_dir / "oom_run" / "metrics.csv").open(newline="") as handle:
        rows = {r["stage"]: r for r in csv.DictReader(handle)}
    assert rows["load"]["cpu_pct"] == ""
    assert rows["load"]["mem_mb"] == ""
    assert rows["load"]["rows"] == ""
    assert rows["transform"]["rows"] == ""
    assert rows["transform"]["mem_mb"] == "8012.4"


def test_missing_evidence_run_has_no_cause_in_logs(runs_dir: Path) -> None:
    log_text = (runs_dir / "missing_evidence_run" / "logs" / "transform.log").read_text()
    for hint in ("MemoryError", "Traceback", "TypeError", "lock", "401", "out of memory"):
        assert hint not in log_text
    bundle = _load(runs_dir, "missing_evidence_run")
    transform = bundle.get_stage("transform")
    assert transform is not None
    assert transform.error == "transform exited with status 1"
    baseline = _load(runs_dir, "good_run").get_stage("transform")
    assert baseline is not None
    assert transform.tool_version == baseline.tool_version
    assert transform.config == baseline.config


def test_auth_run_plants_fake_secret_for_redaction_tests(runs_dir: Path) -> None:
    bundle = _load(runs_dir, "auth_run")
    load = bundle.get_stage("load")
    assert load is not None
    assert load.config["dsn"] == "postgresql://loader:hunter2@db.internal:5432/orders"
    log_text = (runs_dir / "auth_run" / "logs" / "load.log").read_text()
    assert "hunter2" in log_text


def test_generation_is_deterministic(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    gen_runs.generate_all(first)
    gen_runs.generate_all(second)
    for run_id in EXPECTED_SCENARIOS:
        for rel in ["run.json", "metrics.csv"] + [
            f"logs/{stage}.log" for stage in gen_runs.STAGE_ORDER
        ]:
            assert (first / run_id / rel).read_bytes() == (second / run_id / rel).read_bytes()


def test_log_lines_are_timestamped_and_levelled(runs_dir: Path) -> None:
    for line in (runs_dir / "good_run" / "logs" / "ingest.log").read_text().splitlines():
        timestamp, level, message = line.split(" ", 2)
        assert timestamp.endswith("Z")
        assert level.strip() in {"INFO", "WARN", "ERROR"}
        assert message


def test_cli_writes_bundles(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "cli_runs"
    assert gen_runs.main(["--runs-dir", str(target)]) == 0
    out = capsys.readouterr().out
    assert "generated 7 run bundles" in out
    assert len([p for p in target.iterdir() if p.is_dir()]) == 7
