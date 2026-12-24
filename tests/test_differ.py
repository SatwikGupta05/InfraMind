"""Tests for the deterministic baseline diff (app/differ.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import differ, parser
from app.models import DiffItem
from lab import gen_runs, real_adapter


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


def _diff(runs_dir: Path, candidate: str, baseline: str = "good_run") -> list[DiffItem]:
    current = parser.load_run(runs_dir / candidate)
    base = parser.load_run(runs_dir / baseline)
    return differ.diff_runs(current, base)


def _find(items: list[DiffItem], stage: str, field: str) -> DiffItem:
    matches = [i for i in items if i.stage == stage and i.field == field]
    assert matches, f"no diff item for {stage}.{field}; have {[(i.stage, i.field) for i in items]}"
    assert len(matches) == 1
    return matches[0]


def test_good_run_vs_itself_has_no_diffs(runs_dir: Path) -> None:
    assert _diff(runs_dir, "good_run") == []


def test_version_run_shows_tool_version_diff_on_failure_point(runs_dir: Path) -> None:
    items = _diff(runs_dir, "version_run")
    tv = _find(items, "transform", "tool_version")
    assert (tv.baseline, tv.current) == ("pandas-transform 2.0.3", "pandas-transform 3.0.0")
    assert tv.severity == "critical"
    status = _find(items, "transform", "status")
    assert (status.baseline, status.current, status.severity) == ("success", "failed", "critical")
    error = _find(items, "transform", "error")
    assert "chunksize" in (error.current or "")
    assert error.severity == "critical"
    load = _find(items, "load", "status")
    assert (load.current, load.severity) == ("skipped", "info")


def test_oom_run_shows_critical_memory_spike(runs_dir: Path) -> None:
    items = _diff(runs_dir, "oom_run")
    mem = _find(items, "transform", "metrics.mem_mb")
    assert (mem.baseline, mem.current, mem.severity) == (2150.6, 8012.4, "critical")
    assert "3.73x" in (mem.note or "")
    rows = _find(items, "transform", "metrics.rows")
    assert (rows.baseline, rows.current, rows.severity) == (50000, None, "warning")
    assert _find(items, "transform", "status").severity == "critical"


def test_stall_run_is_reported_as_stalled_and_slow(runs_dir: Path) -> None:
    items = _diff(runs_dir, "stall_run")
    status = _find(items, "load", "status")
    assert (status.current, status.severity) == ("stalled", "critical")
    duration = _find(items, "load", "duration_s")
    assert duration.baseline == 35.2 and duration.current == 900.0
    assert duration.severity == "warning"
    assert _find(items, "load", "log_warnings").severity == "warning"
    assert _find(items, "load", "metrics.rows").severity == "warning"


def test_auth_run_reports_error_and_config_change(runs_dir: Path) -> None:
    items = _diff(runs_dir, "auth_run")
    error = _find(items, "load", "error")
    assert "401" in (error.current or "") and error.severity == "critical"
    assert _find(items, "load", "status").severity == "critical"
    assert _find(items, "load", "log_errors").severity == "warning"
    cfg = _find(items, "load", "config.dsn")
    assert cfg.baseline is None and "hunter2" in str(cfg.current)
    assert cfg.severity == "warning"


def test_schema_drift_is_evidenced_by_validate_error_and_ingest_warning(runs_dir: Path) -> None:
    items = _diff(runs_dir, "schema_drift_run")
    err = _find(items, "validate", "error")
    assert "missing columns ['price']" in (err.current or "")
    assert err.severity == "critical"
    assert _find(items, "validate", "status").severity == "critical"
    assert _find(items, "ingest", "log_warnings").severity == "warning"
    for downstream in ("transform", "load"):
        stage_items = differ.diffs_for_stage(items, downstream)
        assert [(i.field, i.severity) for i in stage_items] == [("status", "info")]


def test_skipped_stages_do_not_emit_detail_noise(runs_dir: Path) -> None:
    items = _diff(runs_dir, "oom_run")
    load_items = differ.diffs_for_stage(items, "load")
    assert [i.field for i in load_items] == ["status"]


def test_missing_evidence_run_has_no_causal_clue(runs_dir: Path) -> None:
    items = _diff(runs_dir, "missing_evidence_run")
    fields = {(i.stage, i.field) for i in items}
    assert ("transform", "status") in fields
    assert ("transform", "error") in fields
    # nothing points at a tool upgrade, memory, lock or auth cause
    assert ("transform", "tool_version") not in fields
    blob = json.dumps([i.model_dump(mode="json") for i in items]).lower()
    for hint in ("memoryerror", "exit code 137", "3.0.0", "lock", "401", "out of memory"):
        assert hint not in blob


def test_real_failure_diff_against_real_baseline(runs_dir: Path) -> None:
    items = _diff(runs_dir, "real_fail_run", baseline="real_good_run")
    status = _find(items, "Run tests", "status")
    assert (status.baseline, status.current, status.severity) == ("success", "failed", "critical")
    error = _find(items, "Run tests", "error")
    assert "exit code 2" in (error.current or "")
    assert _find(items, "Run tests", "log_errors").severity == "warning"
    assert all(i.stage != "run" for i in items)  # run identity keys excluded
    assert differ.diffs_for_stage(items, "Complete job")[0].severity == "info"


def test_diff_is_deterministic_and_round_trips(runs_dir: Path) -> None:
    first = _diff(runs_dir, "oom_run")
    second = _diff(runs_dir, "oom_run")
    assert first == second
    dumped = json.dumps([i.model_dump(mode="json") for i in first])
    assert json.loads(dumped) == [i.model_dump(mode="json") for i in first]


def test_diff_ids_are_unique_and_stable(runs_dir: Path) -> None:
    for candidate in ("schema_drift_run", "oom_run", "stall_run", "auth_run", "version_run"):
        items = _diff(runs_dir, candidate)
        ids = [differ.diff_item_id(item) for item in items]
        assert len(ids) == len(set(ids)), f"duplicate diff ids for {candidate}"
        assert all(identifier.startswith("diff:") for identifier in ids)
    items = _diff(runs_dir, "oom_run")
    assert differ.diff_item_id(_find(items, "transform", "metrics.mem_mb")) == (
        "diff:transform:metrics.mem_mb"
    )


def test_summarize_diff_counts(runs_dir: Path) -> None:
    items = _diff(runs_dir, "schema_drift_run")
    summary = differ.summarize_diff(items)
    assert summary["critical"] == 2  # validate status + error
    assert summary["critical"] + summary["warning"] + summary["info"] == len(items)
    assert len(differ.critical_diffs(items)) == summary["critical"]
    assert len(differ.diffs_for_stage(items, "validate")) >= 2
