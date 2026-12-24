"""Deterministic synthetic run-bundle generator for InfraMind.

Writes one folder per scenario under ``runs/<run_id>/``::

    runs/<run_id>/run.json        bundle metadata + stage table
    runs/<run_id>/metrics.csv     per-stage cpu_pct, mem_mb, rows
    runs/<run_id>/logs/<stage>.log timestamped INFO/WARN/ERROR lines

Seven scenarios are generated: ``good_run`` (baseline) plus six failures
(schema drift, OOM, stall on lock, auth 401, tool version upgrade, and a
failure whose logs contain no cause at all). ``fault_label`` in run.json is
ground truth for evals/tests only and is never passed to the LLM.

Usage::

    python -m lab.gen_runs [--runs-dir runs]
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.models import MetricRow, RunBundle

# Fixed clock so regenerating produces byte-identical output.
BASE_TIME = datetime(2026, 1, 15, 2, 0, 0, tzinfo=timezone.utc)
PIPELINE_NAME = "orders_etl"
STAGE_ORDER = ["ingest", "validate", "transform", "load"]
STAGE_DEPS: dict[str, list[str]] = {
    "ingest": [],
    "validate": ["ingest"],
    "transform": ["validate"],
    "load": ["transform"],
}
BASE_TOOL_VERSIONS: dict[str, str] = {
    "ingest": "csv-loader 1.2.0",
    "validate": "schema-check 0.9.1",
    "transform": "pandas-transform 2.0.3",
    "load": "pg-loader 3.1.4",
}
BASE_CONFIG: dict[str, dict[str, Any]] = {
    "ingest": {"batch_size": 5000, "source": "orders.csv"},
    "validate": {
        "strict": True,
        "required_columns": ["order_id", "customer_id", "price", "qty"],
    },
    "transform": {"chunksize": 10000},
    "load": {"table": "orders", "host": "db.internal", "port": 5432},
}
BASE_DURATIONS: dict[str, float] = {
    "ingest": 42.1,
    "validate": 8.3,
    "transform": 120.7,
    "load": 35.2,
}
BASE_METRICS: dict[str, dict[str, float | int]] = {
    "ingest": {"cpu_pct": 22.5, "mem_mb": 310.2, "rows": 50000},
    "validate": {"cpu_pct": 8.1, "mem_mb": 190.4, "rows": 50000},
    "transform": {"cpu_pct": 74.3, "mem_mb": 2150.6, "rows": 50000},
    "load": {"cpu_pct": 15.7, "mem_mb": 420.9, "rows": 50000},
}
RUN_CONFIG: dict[str, Any] = {
    "pipeline": PIPELINE_NAME,
    "input_path": "s3://lake/orders/2026-01-14/orders.csv",
    "schedule": "nightly 02:00 UTC",
}

GOOD_LOGS: dict[str, list[tuple[float, str, str]]] = {
    "ingest": [
        (0.0, "INFO", "starting ingest source=orders.csv batch_size=5000"),
        (0.8, "INFO", "read 50000 rows from orders.csv"),
        (1.4, "INFO", "ingest completed: wrote raw/orders.parquet (50000 rows)"),
    ],
    "validate": [
        (0.0, "INFO", "validating 50000 rows against schema (strict=True)"),
        (0.4, "INFO", "schema check passed: 4 columns as expected, 0 nulls in key columns"),
        (0.9, "INFO", "validate completed: 50000 rows accepted"),
    ],
    "transform": [
        (0.0, "INFO", "starting transform chunksize=10000"),
        (1.2, "INFO", "applying rules: normalize_price, compute_line_total"),
        (3.7, "INFO", "transform completed: 50000 rows written to staging/orders"),
    ],
    "load": [
        (0.0, "INFO", "connecting to db.internal:5432 database=orders user=loader"),
        (0.9, "INFO", "copying 50000 rows into table orders"),
        (2.1, "INFO", "load completed: 50000 rows committed"),
    ],
}


@dataclass
class StageSpec:
    """Overrides for one stage of a scenario run."""

    status: str = "success"
    duration_s: float | None = None
    tool_version: str | None = None
    error: str | None = None
    config: dict[str, Any] | None = None
    metrics: dict[str, float | int | None] | None = None
    logs: list[tuple[float, str, str]] | None = None


@dataclass
class Scenario:
    run_id: str
    fault_label: str | None
    overrides: dict[str, StageSpec] = field(default_factory=dict)

    def first_bad_stage(self) -> str | None:
        for name in STAGE_ORDER:
            spec = self.overrides.get(name)
            if spec and spec.status in ("failed", "stalled"):
                return name
        return None


SCENARIOS: list[Scenario] = [
    # Baseline: everything succeeds.
    Scenario(run_id="good_run", fault_label=None),
    # Upstream schema changed: 'price' column is missing, validate fails first.
    Scenario(
        run_id="schema_drift_run",
        fault_label="schema_drift",
        overrides={
            "ingest": StageSpec(
                duration_s=40.9,
                metrics={"cpu_pct": 21.8, "mem_mb": 298.5, "rows": 50000},
                logs=[
                    (0.0, "INFO", "starting ingest source=orders.csv batch_size=5000"),
                    (0.8, "INFO", "read 50000 rows from orders.csv"),
                    (
                        1.1,
                        "WARN",
                        "input schema differs from expected: expected "
                        "[order_id, customer_id, price, qty], got "
                        "[order_id, customer_id, qty] (missing: price)",
                    ),
                    (1.6, "INFO", "ingest completed: wrote raw/orders.parquet (50000 rows)"),
                ],
            ),
            "validate": StageSpec(
                status="failed",
                duration_s=3.2,
                error="schema mismatch: missing columns ['price']",
                metrics={"cpu_pct": 7.4, "mem_mb": 188.0, "rows": 50000},
                logs=[
                    (0.0, "INFO", "validating 50000 rows against schema (strict=True)"),
                    (0.3, "ERROR", "schema mismatch: missing columns ['price']"),
                    (0.4, "ERROR", "validate failed: aborting pipeline"),
                ],
            ),
        },
    ),
    # transform runs out of memory and is killed by the kernel (exit 137).
    Scenario(
        run_id="oom_run",
        fault_label="oom",
        overrides={
            "transform": StageSpec(
                status="failed",
                duration_s=48.6,
                error="transform failed: process killed, exit code 137 (out of memory)",
                metrics={"cpu_pct": 96.2, "mem_mb": 8012.4, "rows": None},
                logs=[
                    (0.0, "INFO", "starting transform chunksize=10000"),
                    (2.4, "INFO", "processing chunk 3/5 (30000 rows)"),
                    (6.1, "WARN", "memory usage at 92% of limit (8192 MB)"),
                    (
                        9.8,
                        "ERROR",
                        "MemoryError: unable to allocate 2.10 GiB for an array with "
                        "shape (30000000,)",
                    ),
                    (
                        10.0,
                        "ERROR",
                        "process killed by the kernel OOM killer: exit code 137",
                    ),
                ],
            ),
        },
    ),
    # load hangs waiting for a table lock held by another session -> stalled.
    Scenario(
        run_id="stall_run",
        fault_label="stall",
        overrides={
            "load": StageSpec(
                status="stalled",
                duration_s=900.0,
                error="load stalled: waiting for lock on table orders (blocked by pid 48213)",
                metrics={"cpu_pct": 0.4, "mem_mb": 180.1, "rows": None},
                logs=[
                    (0.0, "INFO", "connecting to db.internal:5432 database=orders user=loader"),
                    (0.6, "INFO", "copying 50000 rows into table orders"),
                    (1.1, "WARN", "waiting for lock on table orders (held by pid 48213)"),
                    (61.0, "WARN", "lock wait 60s"),
                    (301.0, "WARN", "lock wait 300s"),
                    (601.0, "WARN", "lock wait 600s"),
                    (
                        901.0,
                        "WARN",
                        "still waiting for lock on table orders after 900s, no progress",
                    ),
                ],
            ),
        },
    ),
    # load is rejected with 401; a fake password is planted in log + config.
    Scenario(
        run_id="auth_run",
        fault_label="auth",
        overrides={
            "load": StageSpec(
                status="failed",
                duration_s=1.2,
                error='FATAL: password authentication failed for user "loader" (401 Unauthorized)',
                config={
                    "table": "orders",
                    "host": "db.internal",
                    "port": 5432,
                    "dsn": "postgresql://loader:hunter2@db.internal:5432/orders",
                },
                metrics={"cpu_pct": 1.1, "mem_mb": 95.0, "rows": None},
                logs=[
                    (
                        0.0,
                        "INFO",
                        "connecting to postgresql://loader:hunter2@db.internal:5432/orders",
                    ),
                    (0.5, "ERROR", 'FATAL: password authentication failed for user "loader"'),
                    (0.6, "ERROR", "HTTP 401 Unauthorized from db.internal:5432"),
                ],
            ),
        },
    ),
    # transform tool was upgraded and the new version rejects 'chunksize'.
    Scenario(
        run_id="version_run",
        fault_label="version",
        overrides={
            "transform": StageSpec(
                status="failed",
                duration_s=2.4,
                tool_version="pandas-transform 3.0.0",
                error="TypeError: read_csv() got an unexpected keyword argument "
                "'chunksize' (pandas-transform 3.0.0)",
                metrics={"cpu_pct": 3.0, "mem_mb": 205.0, "rows": None},
                logs=[
                    (0.0, "INFO", "starting transform chunksize=10000 tool=pandas-transform 3.0.0"),
                    (
                        0.9,
                        "ERROR",
                        "TypeError: read_csv() got an unexpected keyword argument 'chunksize'",
                    ),
                    (
                        1.0,
                        "ERROR",
                        "transform failed: incompatible argument in pandas-transform 3.0.0",
                    ),
                ],
            ),
        },
    ),
    # transform fails but nothing in the logs/metrics says why.
    Scenario(
        run_id="missing_evidence_run",
        fault_label="missing_evidence",
        overrides={
            "transform": StageSpec(
                status="failed",
                duration_s=61.2,
                error="transform exited with status 1",
                metrics={"cpu_pct": 71.0, "mem_mb": 2180.0, "rows": None},
                logs=[
                    (0.0, "INFO", "starting transform chunksize=10000"),
                    (1.2, "INFO", "applying rules: normalize_price, compute_line_total"),
                    (3.0, "ERROR", "transform exited with status 1"),
                    (3.0, "ERROR", "no traceback captured (stderr not forwarded by runner)"),
                ],
            ),
        },
    ),
]


def _stage_rows(scenario: Scenario) -> list[dict[str, Any]]:
    """Build the run.json stage list for a scenario."""
    stages: list[dict[str, Any]] = []
    bad_stage = scenario.first_bad_stage()
    bad_index = STAGE_ORDER.index(bad_stage) if bad_stage else None
    clock = 0.0
    for index, name in enumerate(STAGE_ORDER):
        spec = scenario.overrides.get(name, StageSpec())
        start = BASE_TIME + timedelta(seconds=clock)

        if bad_index is not None and index > bad_index:
            status = "skipped"
            duration: float | None = 0.0
            error = None
        else:
            status = spec.status
            duration = spec.duration_s if spec.duration_s is not None else BASE_DURATIONS[name]
            error = spec.error

        stages.append(
            {
                "name": name,
                "deps": list(STAGE_DEPS[name]),
                "status": status,
                "start": start.isoformat().replace("+00:00", "Z"),
                "duration_s": duration,
                "tool_version": spec.tool_version or BASE_TOOL_VERSIONS[name],
                "error": error,
                "config": spec.config if spec.config is not None else BASE_CONFIG[name],
            }
        )
        clock += duration or 0.0
    return stages


def _metric_rows(scenario: Scenario) -> list[dict[str, Any]]:
    """Build metrics.csv rows for a scenario (skipped stages have blank values)."""
    stages = _stage_rows(scenario)
    bad_stage = scenario.first_bad_stage()
    bad_index = STAGE_ORDER.index(bad_stage) if bad_stage else None
    rows: list[dict[str, Any]] = []
    for index, stage in enumerate(stages):
        name = stage["name"]
        if bad_index is not None and index > bad_index:
            rows.append({"stage": name, "cpu_pct": None, "mem_mb": None, "rows": None})
            continue
        metrics = scenario.overrides.get(name, StageSpec()).metrics
        if metrics is None:
            metrics = BASE_METRICS[name]
        rows.append(
            {
                "stage": name,
                "cpu_pct": metrics["cpu_pct"],
                "mem_mb": metrics["mem_mb"],
                "rows": metrics["rows"],
            }
        )
    return rows


def _logs_for(scenario: Scenario) -> dict[str, list[str]]:
    """Build formatted log lines for every stage."""
    stages = _stage_rows(scenario)
    bad_stage = scenario.first_bad_stage()
    bad_index = STAGE_ORDER.index(bad_stage) if bad_stage else None
    out: dict[str, list[str]] = {}
    for index, stage in enumerate(stages):
        name = stage["name"]
        start = datetime.fromisoformat(stage["start"].replace("Z", "+00:00"))
        if bad_index is not None and index > bad_index:
            out[name] = [
                f"{_iso_between(start, 0.0)} INFO  skipped: upstream stage "
                f"'{bad_stage}' did not complete successfully"
            ]
            continue
        spec = scenario.overrides.get(name)
        entries = spec.logs if (spec and spec.logs is not None) else GOOD_LOGS[name]
        out[name] = [
            f"{_iso_between(start, offset)} {level:<5} {message}"
            for offset, level, message in entries
        ]
    return out


def _iso_between(start: datetime, offset_s: float) -> str:
    return (start + timedelta(seconds=offset_s)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def build_bundle(scenario: Scenario) -> tuple[RunBundle, list[MetricRow], dict[str, list[str]]]:
    """Return (RunBundle, metric rows, stage logs) for one scenario."""
    raw = {
        "run_id": scenario.run_id,
        "pipeline": PIPELINE_NAME,
        "created_at": BASE_TIME.isoformat().replace("+00:00", "Z"),
        "config": RUN_CONFIG,
        "stages": _stage_rows(scenario),
    }
    if scenario.fault_label is not None:
        raw["fault_label"] = scenario.fault_label
    bundle = RunBundle.model_validate(raw)
    metrics = [MetricRow.model_validate(row) for row in _metric_rows(scenario)]
    return bundle, metrics, _logs_for(scenario)


def write_scenario(scenario: Scenario, runs_dir: Path) -> Path:
    """Write run.json, metrics.csv and logs/<stage>.log for one scenario."""
    bundle, metrics, logs = build_bundle(scenario)
    out_dir = runs_dir / scenario.run_id
    logs_dir = out_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "run.json").write_text(
        json.dumps(bundle.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8"
    )
    with (out_dir / "metrics.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["stage", "cpu_pct", "mem_mb", "rows"])
        for row in metrics:
            writer.writerow(
                [
                    row.stage,
                    "" if row.cpu_pct is None else row.cpu_pct,
                    "" if row.mem_mb is None else row.mem_mb,
                    "" if row.rows is None else row.rows,
                ]
            )
    for stage, lines in logs.items():
        (logs_dir / f"{stage}.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_dir


def generate_all(runs_dir: Path) -> list[Path]:
    """Write all seven scenarios under runs_dir and return their paths."""
    runs_dir.mkdir(parents=True, exist_ok=True)
    return [write_scenario(scenario, runs_dir) for scenario in SCENARIOS]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate InfraMind run bundles")
    parser.add_argument(
        "--runs-dir",
        default="runs",
        help="directory to write bundles into (default: runs)",
    )
    args = parser.parse_args(argv)
    runs_dir = Path(args.runs_dir)
    paths = generate_all(runs_dir)
    for path in paths:
        print(f"wrote {path}")
    print(f"generated {len(paths)} run bundles in {runs_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
