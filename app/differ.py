"""Deterministic diff of a run against its baseline run.

``diff_runs(current, baseline)`` walks the stage table of both bundles and emits
``DiffItem`` objects (stage, field, baseline value, current value, severity,
note) that later stages can cite as evidence. No LLM, no randomness: the same
two bundles always produce the same list in the same order.

What is compared
- run-level metadata: ``pipeline`` and run ``config`` keys (except run identity
  keys that always differ between runs: run_id, job_id, html_url, head_sha,
  head_branch, conclusion)
- per stage: presence, effective status, tool_version, error text, stage
  config keys, duration_s, metrics (cpu_pct, mem_mb, rows), log line count and
  log ERROR / WARN counts
- stages that are effectively ``skipped`` in the current run (downstream of the
  failure point) only produce a status item, not duration/metric/log noise

Severity rules
- critical: a stage became ``failed``/``stalled``; a tool_version change on the
  failure point; memory grew to >= 2x baseline by at least 500 MB; a new error
  message
- warning: tool_version change on a healthy stage; duration ratio >= 2x or
  <= 0.5x; mem or cpu ratio >= 2x or <= 0.5x; rows dropped to blank; a stage
  disappeared; a config value changed; more ERROR / WARN log lines than baseline
- info: everything else (small shifts, new stages, skipped downstream stages,
  log line count changes)
"""

from __future__ import annotations

from typing import Any

from app.models import DiffItem, Severity
from app.parser import ParsedRun
from app.stages import StageRow, build_stage_table, find_first_failure

RUN_STAGE = "run"

DIFF_CHECKED_CATEGORIES: tuple[str, ...] = (
    "tool versions",
    "config keys",
    "env var names",
    "resource limits",
    "row counts",
    "stage durations",
)

# Run config keys that identify a run rather than describe the pipeline.
RUN_IDENTITY_KEYS = {
    "run_id",
    "job_id",
    "html_url",
    "head_sha",
    "head_branch",
    "conclusion",
    "created_at",
    "fetched_at",
}

DURATION_REL_MIN = 0.20  # 20% relative change at minimum
DURATION_ABS_MIN = 2.0  # seconds
DURATION_RATIO = 2.0  # ratio treated as a significant slowdown/speedup
CPU_REL_MIN = 0.25
CPU_ABS_MIN = 5.0
MEM_REL_MIN = 0.25
MEM_ABS_MIN = 100.0
MEM_CRITICAL_RATIO = 2.0
MEM_CRITICAL_DELTA = 500.0


def _ratio(current: float, baseline: float) -> float | None:
    if baseline == 0:
        return None
    return current / baseline


def _rel_change(current: float, baseline: float) -> float | None:
    if baseline == 0:
        return None
    return abs(current - baseline) / abs(baseline)


def _item(
    stage: str,
    field: str,
    baseline: Any,
    current: Any,
    severity: Severity = "info",
    note: str | None = None,
) -> DiffItem:
    return DiffItem(
        stage=stage, field=field, baseline=baseline, current=current, severity=severity, note=note
    )


def diff_item_id(item: DiffItem) -> str:
    """Stable citation id for a diff item (unique per stage+field)."""
    field = item.field.replace(" ", "_")
    stage = item.stage.replace(" ", "_")
    return f"diff:{stage}:{field}"


def _diff_run_metadata(current: ParsedRun, baseline: ParsedRun) -> list[DiffItem]:
    items: list[DiffItem] = []
    if current.bundle.pipeline != baseline.bundle.pipeline:
        items.append(
            _item(
                RUN_STAGE,
                "pipeline",
                baseline.bundle.pipeline,
                current.bundle.pipeline,
                "warning",
                "pipeline name differs",
            )
        )
    base_cfg = baseline.bundle.config or {}
    cur_cfg = current.bundle.config or {}
    for key in sorted(set(base_cfg) | set(cur_cfg)):
        if key in RUN_IDENTITY_KEYS or key == "pipeline":
            continue
        if base_cfg.get(key) != cur_cfg.get(key):
            items.append(
                _item(
                    RUN_STAGE,
                    f"config.{key}",
                    base_cfg.get(key),
                    cur_cfg.get(key),
                    "info",
                    "run config differs",
                )
            )
    return items


def _diff_duration(row: StageRow, base_row: StageRow) -> list[DiffItem]:
    current, baseline = row.duration_s, base_row.duration_s
    if current is None or baseline is None or current == baseline:
        return []
    rel = _rel_change(current, baseline)
    ratio = _ratio(current, baseline)
    if abs(current - baseline) < DURATION_ABS_MIN or rel is None or rel < DURATION_REL_MIN:
        return []
    if ratio is not None and (ratio >= DURATION_RATIO or ratio <= 1 / DURATION_RATIO):
        severity: Severity = "warning"
        note = f"{ratio:.2f}x baseline duration"
    else:
        severity = "info"
        note = f"{rel * 100:.0f}% change in duration"
    return [_item(row.name, "duration_s", baseline, current, severity, note)]


def _diff_metrics(current: ParsedRun, baseline: ParsedRun, row: StageRow) -> list[DiffItem]:
    items: list[DiffItem] = []
    cur = current.metrics.get(row.name)
    base = baseline.metrics.get(row.name)
    if cur is None and base is None:
        return items
    if cur is None or base is None:
        side = "current" if cur is None else "baseline"
        items.append(
            _item(
                row.name,
                "metrics.row",
                base is not None,
                cur is not None,
                "info",
                f"metrics row missing on {side} side",
            )
        )
        return items

    cur_mem, base_mem = cur.mem_mb, base.mem_mb
    if cur_mem != base_mem:
        if cur_mem is None or base_mem is None:
            items.append(
                _item(row.name, "metrics.mem_mb", base_mem, cur_mem, "warning",
                      "memory value became blank")
            )
        else:
            rel = _rel_change(float(cur_mem), float(base_mem))
            delta = float(cur_mem) - float(base_mem)
            ratio = _ratio(float(cur_mem), float(base_mem)) or 0.0
            if delta >= MEM_CRITICAL_DELTA and ratio >= MEM_CRITICAL_RATIO:
                items.append(
                    _item(row.name, "metrics.mem_mb", base_mem, cur_mem, "critical",
                          f"memory grew to {ratio:.2f}x baseline (+{delta:.0f} MB)")
                )
            elif (rel is not None and rel >= MEM_REL_MIN) or abs(delta) >= MEM_ABS_MIN:
                severity: Severity = (
                    "warning" if ratio >= MEM_CRITICAL_RATIO or ratio <= 0.5 else "info"
                )
                items.append(
                    _item(row.name, "metrics.mem_mb", base_mem, cur_mem, severity,
                          f"memory changed by {delta:+.1f} MB")
                )

    cur_cpu, base_cpu = cur.cpu_pct, base.cpu_pct
    if cur_cpu != base_cpu:
        if cur_cpu is None or base_cpu is None:
            items.append(
                _item(row.name, "metrics.cpu_pct", base_cpu, cur_cpu, "info",
                      "cpu value became blank")
            )
        else:
            rel = _rel_change(float(cur_cpu), float(base_cpu))
            delta = float(cur_cpu) - float(base_cpu)
            if (rel is not None and rel >= CPU_REL_MIN) or abs(delta) >= CPU_ABS_MIN:
                ratio = _ratio(float(cur_cpu), float(base_cpu)) or 0.0
                severity = "warning" if ratio >= 2.0 or ratio <= 0.5 else "info"
                items.append(
                    _item(row.name, "metrics.cpu_pct", base_cpu, cur_cpu, severity,
                          f"cpu changed by {delta:+.1f} pct points")
                )

    if cur.rows != base.rows:
        if cur.rows is None:
            items.append(
                _item(row.name, "metrics.rows", base.rows, None, "warning",
                      "row count missing in current run")
            )
        elif base.rows is None:
            items.append(
                _item(row.name, "metrics.rows", None, cur.rows, "info",
                      "row count present only in current run")
            )
        else:
            rel = _rel_change(float(cur.rows), float(base.rows))
            severity = "warning" if rel is not None and rel >= 0.2 else "info"
            items.append(
                _item(row.name, "metrics.rows", base.rows, cur.rows, severity,
                      f"row count changed by {int(cur.rows) - int(base.rows):+d}")
            )
    return items


def _diff_logs(row: StageRow, base_row: StageRow) -> list[DiffItem]:
    items: list[DiffItem] = []
    if row.log_lines != base_row.log_lines:
        items.append(
            _item(row.name, "log_lines", base_row.log_lines, row.log_lines, "info",
                  f"{row.log_lines - base_row.log_lines:+d} log lines")
        )
    if row.log_errors != base_row.log_errors:
        severity: Severity = "warning" if row.log_errors > base_row.log_errors else "info"
        items.append(
            _item(row.name, "log_errors", base_row.log_errors, row.log_errors, severity,
                  f"{row.log_errors - base_row.log_errors:+d} ERROR lines")
        )
    if row.log_warnings != base_row.log_warnings:
        severity = "warning" if row.log_warnings > base_row.log_warnings else "info"
        items.append(
            _item(row.name, "log_warnings", base_row.log_warnings, row.log_warnings, severity,
                  f"{row.log_warnings - base_row.log_warnings:+d} WARN lines")
        )
    return items


def _diff_stage(
    current: ParsedRun,
    baseline: ParsedRun,
    row: StageRow | None,
    base_row: StageRow | None,
    failure_stage: str | None,
) -> list[DiffItem]:
    if row is None and base_row is None:
        return []
    if row is None and base_row is not None:
        return [
            _item(base_row.name, "present", True, False, "warning",
                  "stage missing from current run")
        ]
    if row is not None and base_row is None:
        return [
            _item(row.name, "present", False, True, "info",
                  "stage only present in current run")
        ]
    assert row is not None and base_row is not None
    items: list[DiffItem] = []

    if row.effective_status != base_row.effective_status:
        severity: Severity
        if row.effective_status in ("failed", "stalled"):
            severity = "critical"
            note = f"{base_row.effective_status} -> {row.effective_status}"
        elif row.effective_status == "skipped":
            severity = "info"
            note = f"downstream of failure at '{failure_stage}'"
        else:
            severity = "warning"
            note = f"{base_row.effective_status} -> {row.effective_status}"
        items.append(
            _item(row.name, "status", base_row.effective_status, row.effective_status,
                  severity, note)
        )

    # Downstream skipped stages are noise for detail comparisons.
    if row.effective_status == "skipped":
        return items

    if row.tool_version != base_row.tool_version:
        severity = "critical" if row.name == failure_stage else "warning"
        items.append(
            _item(row.name, "tool_version", base_row.tool_version, row.tool_version,
                  severity, "tool version differs from baseline")
        )

    if row.error != base_row.error:
        severity = "critical" if row.error and not base_row.error else "warning"
        items.append(
            _item(row.name, "error", base_row.error, row.error, severity,
                  "error message differs from baseline")
        )

    base_cfg = _stage_config(baseline, row.name)
    cur_cfg = _stage_config(current, row.name)
    for key in sorted(set(base_cfg) | set(cur_cfg)):
        if base_cfg.get(key) != cur_cfg.get(key):
            items.append(
                _item(row.name, f"config.{key}", base_cfg.get(key), cur_cfg.get(key),
                      "warning", "stage config differs from baseline")
            )

    items.extend(_diff_duration(row, base_row))
    items.extend(_diff_metrics(current, baseline, row))
    items.extend(_diff_logs(row, base_row))
    return items


def _stage_config(parsed: ParsedRun, name: str) -> dict[str, Any]:
    stage = parsed.bundle.get_stage(name)
    if stage is None:
        return {}
    return dict(stage.config or {})


def diff_runs(current: ParsedRun, baseline: ParsedRun) -> list[DiffItem]:
    """Return deterministic DiffItems describing how ``current`` differs from ``baseline``."""
    cur_table = build_stage_table(current)
    base_table = build_stage_table(baseline)
    cur_by_name = {row.name: row for row in cur_table}
    base_by_name = {row.name: row for row in base_table}
    failure = find_first_failure(cur_table, current)
    failure_stage = failure.stage if failure else None

    items: list[DiffItem] = []
    items.extend(_diff_run_metadata(current, baseline))

    ordered_names: list[str] = [row.name for row in cur_table]
    seen = set(ordered_names)
    for row in base_table:
        if row.name not in seen:
            ordered_names.append(row.name)
            seen.add(row.name)

    for name in ordered_names:
        items.extend(
            _diff_stage(
                current,
                baseline,
                cur_by_name.get(name),
                base_by_name.get(name),
                failure_stage,
            )
        )
    return items


def summarize_diff(items: list[DiffItem]) -> dict[str, int]:
    """Count diff items by severity."""
    summary = {"critical": 0, "warning": 0, "info": 0}
    for item in items:
        summary[item.severity] = summary.get(item.severity, 0) + 1
    return summary


def diffs_for_stage(items: list[DiffItem], stage: str) -> list[DiffItem]:
    return [item for item in items if item.stage == stage]


def critical_diffs(items: list[DiffItem]) -> list[DiffItem]:
    return [item for item in items if item.severity == "critical"]
