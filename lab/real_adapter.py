"""Adapter: real GitHub Actions job logs -> InfraMind run bundles.

Turns a downloaded GitHub Actions job (``job.json`` from the REST API plus its
plain-text job log) into the same bundle layout the synthetic generator writes:
``run.json`` + ``metrics.csv`` + ``logs/<stage>.log``.

Mapping
- stage      = job step (name, conclusion, started_at/completed_at)
- deps       = previous step in the job (sequential chain)
- status     = success | failed | skipped (GitHub conclusion mapped)
- error      = last ERROR-level log line of a failed step
- tool_version = action ref for ``Run actions/...`` steps, otherwise the Python
                 version parsed from the log's ``pythonLocation`` env block
- metrics    = log_lines per stage (cpu_pct / mem_mb / rows are blank: CI logs
               do not carry resource numbers)
- log lines  = ``<ts> <LEVEL> <message>`` with GitHub markers stripped and
               ``##[error]`` / ``##[warning]`` mapped to ERROR / WARN

The raw fixture lives in ``lab/real/raw/`` and is committed, so building the
bundles never touches the network. Use ``lab/fetch_real.py`` to refresh it.

Usage::

    python -m lab.real_adapter [--raw-dir lab/real/raw] [--runs-dir runs]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.models import MetricRow, RunBundle

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RAW_DIR = PROJECT_ROOT / "lab" / "real" / "raw"

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s?(.*)$")
_PYTHON_RE = re.compile(r"pythonLocation: \S*/Python/(\d+\.\d+\.\d+)/")
_ACTION_STEP_RE = re.compile(r"^Run (actions/[\w.-]+@([0-9a-f]+))")

# Raw fixture pair: (bundle run_id, job json name, log name, fault_label)
REAL_FIXTURES: list[tuple[str, str, str, str | None]] = [
    ("real_good_run", "good_job.json", "good_urllib3.log", None),
    ("real_fail_run", "fail_job.json", "fail_urllib3.log", "real_dependency_error"),
]

_STATUS_MAP = {
    "success": "success",
    "failure": "failed",
    "timed_out": "failed",
    "startup_failure": "failed",
    "skipped": "skipped",
    "neutral": "skipped",
    "cancelled": "skipped",
}


def _slug(name: str, max_len: int = 40) -> str:
    """Filesystem-safe short name for a stage (GitHub step names contain / and :)."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return (slug[:max_len].rstrip("_")) or "stage"


@dataclass
class LogLine:
    ts: datetime
    level: str
    message: str


def _parse_ts(raw: str) -> datetime:
    # GitHub emits 7 fractional digits; keep microseconds.
    if "." in raw:
        head, tail = raw.rstrip("Z").split(".", 1)
        tail = (tail + "000000")[:6]
        return datetime.fromisoformat(f"{head}.{tail}+00:00")
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _fmt_ts(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_log(text: str) -> list[LogLine]:
    """Parse a GitHub Actions job log into timestamped, levelled lines.

    Group markers (``##[group]`` / ``##[endgroup]``) are dropped; ``##[error]``
    and ``##[warning]`` become ERROR / WARN; ANSI escapes and the BOM are stripped.
    """
    lines: list[LogLine] = []
    for raw_line in text.lstrip("\ufeff").splitlines():
        cleaned = _ANSI_RE.sub("", raw_line).rstrip("\r")
        match = _TS_RE.match(cleaned)
        if not match:
            continue
        ts = _parse_ts(match.group(1))
        body = match.group(2).strip()
        if body.startswith("##[group]") or body == "##[endgroup]":
            continue
        level = "INFO"
        if body.startswith("##[error]"):
            level = "ERROR"
            body = body[len("##[error]") :].lstrip()
        elif body.startswith("##[warning]"):
            level = "WARN"
            body = body[len("##[warning]") :].lstrip()
        if body:
            lines.append(LogLine(ts=ts, level=level, message=body))
    return lines


def _step_windows(job: dict[str, Any]) -> list[tuple[dict[str, Any], datetime, datetime]]:
    """Return (step, start, end_exclusive) windows, in execution order."""
    steps = [s for s in job.get("steps", []) if s.get("started_at")]
    starts = sorted(_parse_ts(s["started_at"]) for s in steps)
    windows: list[tuple[dict[str, Any], datetime, datetime]] = []
    for index, step in enumerate(steps):
        start = _parse_ts(step["started_at"])
        if index + 1 < len(starts):
            end = starts[index + 1]
            if step.get("conclusion") in ("failure", "timed_out"):
                # GitHub timestamps have one-second resolution; the ##[error] line
                # lands just after the failed step's nominal end.
                end = end + timedelta(seconds=2)
        else:
            end = max(_parse_ts(step.get("completed_at") or step["started_at"]), start) + timedelta(
                seconds=2
            )
        windows.append((step, start, end))
    return windows


def _assign_lines(
    lines: list[LogLine], windows: list[tuple[dict[str, Any], datetime, datetime]]
) -> list[list[LogLine]]:
    buckets: list[list[LogLine]] = [[] for _ in windows]
    if not windows:
        return buckets
    for line in lines:
        target = len(windows) - 1
        for index, (_step, start, end) in enumerate(windows):
            if start <= line.ts < end:
                target = index
                break
        else:
            for index, (_step, start, _end) in enumerate(windows):
                if start <= line.ts:
                    target = index
        buckets[target].append(line)
    return buckets


def _tool_version(step: dict[str, Any], python_version: str | None) -> str:
    match = _ACTION_STEP_RE.match(step.get("name", ""))
    if match:
        return f"{match.group(1).split('@')[0]}@{match.group(2)[:8]}"
    if python_version:
        return f"python {python_version}"
    return "github-runner"


def build_bundle_from_job(
    job: dict[str, Any],
    log_text: str,
    *,
    run_id: str,
    fault_label: str | None,
    workflow: dict[str, Any] | None = None,
    repo: str | None = None,
) -> tuple[RunBundle, list[MetricRow], dict[str, list[str]]]:
    """Build (RunBundle, MetricRows, stage logs) from one GitHub job + its log."""
    lines = parse_log(log_text)
    windows = _step_windows(job)
    buckets = _assign_lines(lines, windows)
    match = _PYTHON_RE.search(log_text)
    python_version = match.group(1) if match else None

    stages: list[dict[str, Any]] = []
    metrics: list[MetricRow] = []
    logs: dict[str, list[str]] = {}
    previous_name: str | None = None
    for (step, _start, _end), bucket in zip(windows, buckets):
        name = step["name"]
        start = _parse_ts(step["started_at"])
        end = _parse_ts(step.get("completed_at") or step["started_at"])
        status = _STATUS_MAP.get(step.get("conclusion") or "", "failed")
        errors = [line.message for line in bucket if line.level == "ERROR"]
        error = errors[-1] if errors and status == "failed" else None
        stage_config: dict[str, Any] = {}
        if python_version:
            stage_config["python"] = python_version
        log_file = f"{len(stages):02d}_{_slug(name)}.log"
        stages.append(
            {
                "name": name,
                "log_file": f"logs/{log_file}",
                "deps": [previous_name] if previous_name else [],
                "status": status,
                "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "duration_s": round(max((end - start).total_seconds(), 0.0), 3),
                "tool_version": _tool_version(step, python_version),
                "error": error,
                "config": stage_config,
            }
        )
        metrics.append(MetricRow(stage=name, log_lines=len(bucket)))
        if bucket:
            logs[log_file] = [f"{_fmt_ts(l.ts)} {l.level:<5} {l.message}" for l in bucket]
        else:
            logs[log_file] = [
                f"{_fmt_ts(start)} INFO  (no log output captured for this step)"
            ]
        previous_name = name

    job_name = job.get("name", "job")
    repo = repo or (job.get("repository") or {}).get("full_name")
    workflow_name = (workflow or {}).get("name") or (job.get("workflow_name") or "")
    pipeline = "github_actions" + (f":{repo}" if repo else "") + (
        f":{workflow_name}" if workflow_name else ""
    ) + f":{job_name}"
    config = {
        "source": "github_actions_api",
        "repo": repo,
        "workflow": workflow_name or None,
        "workflow_id": (workflow or {}).get("id") or job.get("workflow_id"),
        "job_name": job_name,
        "job_id": job.get("id"),
        "run_id": job.get("run_id"),
        "head_branch": job.get("head_branch"),
        "head_sha": job.get("head_sha"),
        "conclusion": job.get("conclusion"),
        "html_url": job.get("html_url"),
    }
    raw_run: dict[str, Any] = {
        "run_id": run_id,
        "pipeline": pipeline,
        "created_at": job.get("completed_at") or job.get("started_at") or None,
        "config": config,
        "stages": stages,
    }
    if fault_label is not None:
        raw_run["fault_label"] = fault_label
    bundle = RunBundle.model_validate(raw_run)
    return bundle, metrics, logs


def write_bundle(
    bundle: RunBundle, metrics: list[MetricRow], logs: dict[str, list[str]], runs_dir: Path
) -> Path:
    """Write run.json, metrics.csv and logs/<stage>.log for one real bundle."""
    out_dir = runs_dir / bundle.run_id
    logs_dir = out_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run.json").write_text(
        json.dumps(bundle.model_dump(mode="json", exclude_none=False), indent=2) + "\n",
        encoding="utf-8",
    )
    with (out_dir / "metrics.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["stage", "cpu_pct", "mem_mb", "rows", "log_lines"])
        for row in metrics:
            writer.writerow(
                [
                    row.stage,
                    "" if row.cpu_pct is None else row.cpu_pct,
                    "" if row.mem_mb is None else row.mem_mb,
                    "" if row.rows is None else row.rows,
                    row.log_lines if getattr(row, "log_lines", None) is not None else "",
                ]
            )
    for filename, lines in logs.items():
        (logs_dir / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_dir


def generate_all(raw_dir: Path = DEFAULT_RAW_DIR, runs_dir: Path | None = None) -> list[Path]:
    """Build every real-fixture bundle from the committed raw files."""
    runs_dir = runs_dir or (PROJECT_ROOT / "runs")
    manifest_path = raw_dir.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    workflow = manifest.get("workflow", {})
    paths: list[Path] = []
    for run_id, job_file, log_file, fault_label in REAL_FIXTURES:
        job = json.loads((raw_dir / job_file).read_text(encoding="utf-8"))
        log_text = (raw_dir / log_file).read_text(encoding="utf-8-sig")
        bundle, metrics, logs = build_bundle_from_job(
            job,
            log_text,
            run_id=run_id,
            fault_label=fault_label,
            workflow=workflow,
            repo=manifest.get("repo"),
        )
        paths.append(write_bundle(bundle, metrics, logs, runs_dir))
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build bundles from real GitHub Actions logs")
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    parser.add_argument("--runs-dir", default=str(PROJECT_ROOT / "runs"))
    args = parser.parse_args(argv)
    paths = generate_all(Path(args.raw_dir), Path(args.runs_dir))
    for path in paths:
        print(f"wrote {path}")
    print(f"generated {len(paths)} real-log bundles")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
