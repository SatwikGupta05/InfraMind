from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models import (
    Citation,
    DiffItem,
    Finding,
    MetricRow,
    Report,
    RunBundle,
    Stage,
)


def make_bundle(**overrides):
    data = {
        "run_id": "oom_run",
        "fault_label": "oom",
        "pipeline": "orders",
        "created_at": "2026-12-23T09:00:00Z",
        "config": {"TRANSFORM_TIMEOUT_S": "2"},
        "stages": [
            {
                "name": "extract",
                "deps": [],
                "status": "success",
                "start": "2026-12-23T09:00:00Z",
                "duration_s": 0.4,
                "tool_version": "1.0",
                "config": {"source": "orders.csv"},
            },
            {
                "name": "transform",
                "deps": ["extract"],
                "status": "failed",
                "start": "2026-12-23T09:00:01Z",
                "duration_s": 2.1,
                "tool_version": "1.0",
                "error": "Killed (exit 137)",
            },
            {
                "name": "load",
                "deps": ["transform"],
                "status": "skipped",
            },
        ],
    }
    data.update(overrides)
    return data


def test_valid_bundle_parses():
    bundle = RunBundle.model_validate(make_bundle())

    assert bundle.run_id == "oom_run"
    assert bundle.fault_label == "oom"
    assert bundle.stage_names() == ["extract", "transform", "load"]

    transform = bundle.get_stage("transform")
    assert transform is not None
    assert transform.status == "failed"
    assert transform.error == "Killed (exit 137)"
    assert transform.duration_s == pytest.approx(2.1)
    assert isinstance(transform.start, datetime)
    assert bundle.get_stage("missing") is None


def test_bundle_rejects_unknown_status():
    data = make_bundle()
    data["stages"][0]["status"] = "exploded"
    with pytest.raises(ValidationError, match="status"):
        RunBundle.model_validate(data)


def test_bundle_rejects_duplicate_stage_names():
    data = make_bundle()
    data["stages"][2]["name"] = "extract"
    with pytest.raises(ValidationError, match="duplicate stage names"):
        RunBundle.model_validate(data)


def test_bundle_rejects_unknown_dependency():
    data = make_bundle()
    data["stages"][1]["deps"] = ["exrtact"]
    with pytest.raises(ValidationError, match="unknown stage"):
        RunBundle.model_validate(data)


def test_bundle_requires_at_least_one_stage():
    with pytest.raises(ValidationError):
        RunBundle.model_validate(make_bundle(stages=[]))


def test_stage_rejects_negative_duration():
    with pytest.raises(ValidationError):
        Stage(name="extract", status="success", duration_s=-1)


def test_stage_allows_extra_fields():
    stage = Stage(name="extract", status="success", exit_code=0)
    assert stage.model_dump()["exit_code"] == 0


def test_metric_row_bounds():
    row = MetricRow(stage="transform", cpu_pct=93.5, mem_mb=512.0, rows=120)
    assert row.rows == 120

    with pytest.raises(ValidationError):
        MetricRow(stage="transform", mem_mb=-1)
    with pytest.raises(ValidationError):
        MetricRow(stage="transform", rows=-5)


def test_metric_row_is_lenient_about_missing_values():
    row = MetricRow(stage="transform")
    assert row.cpu_pct is None and row.mem_mb is None and row.rows is None


def test_diff_item_defaults():
    item = DiffItem(stage="transform", field="tool_version", baseline="1.4.0", current="1.5.0")
    assert item.severity == "info"
    assert item.current == "1.5.0"


def test_citation_line_must_be_positive():
    with pytest.raises(ValidationError):
        Citation(id="log:load:0", kind="log", stage="load", path="logs/load.log", line=0)


def test_report_round_trip_and_citation_map():
    report = Report(
        run_id="auth_run",
        baseline_run_id="good_run",
        failure_point="load",
        failure_status="failed",
        suspected_cause="Expired database credential rejected with HTTP 401.",
        confidence=0.82,
        evidence_for=[
            Finding(
                claim="load failed with a 401 authentication error",
                citation_ids=["log:load:4"],
            )
        ],
        evidence_against=[Finding(claim="no earlier stage failed", citation_ids=[])],
        ruled_out=[Finding(claim="transform timeout ruled out", citation_ids=["diff:transform:duration_s"])],
        missing_data=["load metrics row is missing"],
        next_check="Rotate the database token and re-run load.",
        citations=[
            Citation(
                id="log:load:4",
                kind="log",
                stage="load",
                path="logs/load.log",
                line=4,
                text="ERROR 401 Unauthorized: token expired",
            )
        ],
        generated_at=datetime(2026, 12, 23, 9, 5, tzinfo=timezone.utc),
    )

    dumped = report.model_dump(mode="json")
    again = Report.model_validate(dumped)
    assert again == report
    assert set(again.citation_map()) == {"log:load:4"}
    assert again.citation_map()["log:load:4"].line == 4


def test_report_rejects_confidence_outside_range():
    with pytest.raises(ValidationError):
        Report(run_id="x", confidence=1.5)
    with pytest.raises(ValidationError):
        Report(run_id="x", confidence=-0.1)


def test_report_mutable_defaults_are_not_shared():
    a = Report(run_id="a")
    b = Report(run_id="b")
    a.missing_data.append("only a")
    assert b.missing_data == []
