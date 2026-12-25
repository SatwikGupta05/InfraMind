"""Deterministic fault-rule evaluation for InfraMind reports.

Each rule evaluates the failing stage and returns one of three states:
- ``fired``: concrete evidence supports this fault class
- ``not_fired``: required data was present and ruled this fault class out
- ``not_checkable``: required data was missing, so the rule could not run

Separating ``not_fired`` from ``not_checkable`` ensures the report never claims
a hypothesis was ruled out when the underlying signal was simply absent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.models import DiffItem
from app.parser import ParsedRun
from app.stages import FirstFailure

RuleStatus = Literal["fired", "not_fired", "not_checkable"]

_OOM_LOG_RE = re.compile(r"(memoryerror|out of memory|\boom\b|exit code 137|oom killer)", re.IGNORECASE)
_STALL_LOG_RE = re.compile(
    r"(waiting (?:for|on) lock|lock wait|could not acquire lock|blocked by run \d+|"
    r"queued behind|deadlock|hung|stalled|timed out)",
    re.IGNORECASE,
)
_SCHEMA_LOG_RE = re.compile(
    r"(missing columns|column missing|schema check failed|schema drift|schema mismatch|"
    r"column .* missing|renamed to|unexpected column|unknown column)",
    re.IGNORECASE,
)
_RETRY_LOG_RE = re.compile(
    r"(\bretry\b|\bretries\b|\bretrying\b|\battempt [2-9]\d*\b|attempt \d+ of \d+|connection reset)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RuleResult:
    name: str
    status: RuleStatus
    reason: str
    citation_ids: tuple[str, ...] = ()

    def format_line(self) -> str:
        return f"{self.name}: {self.status.replace('_', ' ')}, {self.reason}"


def _stage_extra(parsed: ParsedRun, stage_name: str) -> dict:
    stage = parsed.bundle.get_stage(stage_name)
    if stage is None:
        return {}
    return dict(stage.model_extra or {})


def evaluate_rules(
    run: ParsedRun,
    baseline: ParsedRun | None,
    failure: FirstFailure,
    diff_items: list[DiffItem] | None = None,
) -> list[RuleResult]:
    """Evaluate all deterministic fault rules against ``failure``."""
    stage = run.bundle.get_stage(failure.stage)
    extra = _stage_extra(run, failure.stage)
    lines = run.lines(failure.stage)
    has_logs = bool(lines)
    log_blob = "\n".join(line.message for line in lines)
    error_blob = failure.error or ""
    diffs = [d for d in (diff_items or []) if d.stage == failure.stage]

    results: list[RuleResult] = []

    # 1. OOM
    exit_code = extra.get("exit_code")
    oom_in_logs = bool(_OOM_LOG_RE.search(log_blob) or _OOM_LOG_RE.search(error_blob))
    mem_critical = any(d.field == "metrics.mem_mb" and d.severity == "critical" for d in diffs)
    if oom_in_logs or exit_code == 137 or mem_critical:
        why = (
            "exit code is 137 (OOM kill)"
            if exit_code == 137
            else "OOM error signal present in logs"
            if oom_in_logs
            else "critical memory spike vs baseline"
        )
        results.append(RuleResult("OOM", "fired", why))
    elif exit_code is not None:
        results.append(RuleResult("OOM", "not_fired", f"exit code is {exit_code}, not 137"))
    elif has_logs:
        results.append(RuleResult("OOM", "not_fired", "no OOM or exit code 137 signal in logs"))
    else:
        results.append(RuleResult("OOM", "not_checkable", "no exit code or stage logs available"))

    # 2. Stall
    stall_in_logs = bool(_STALL_LOG_RE.search(log_blob) or _STALL_LOG_RE.search(error_blob))
    if failure.status == "stalled" or stall_in_logs:
        why = (
            "status is 'stalled'"
            if failure.status == "stalled"
            else "lock wait / timeout signal present in logs"
        )
        results.append(RuleResult("Stall", "fired", why))
    else:
        results.append(
            RuleResult("Stall", "not_fired", f"status is '{failure.status}', not 'stalled'")
        )

    # 3. Version change
    cur_ver = stage.tool_version if stage is not None else None
    base_stage = baseline.bundle.get_stage(failure.stage) if baseline is not None else None
    base_ver = base_stage.tool_version if base_stage is not None else None
    if baseline is None:
        results.append(RuleResult("Version change", "not_checkable", "no baseline run available"))
    elif cur_ver is None and base_ver is None:
        results.append(
            RuleResult("Version change", "not_checkable", "tool_version not recorded on either run")
        )
    elif cur_ver != base_ver:
        results.append(
            RuleResult("Version change", "fired", f"tool version changed {base_ver} -> {cur_ver}")
        )
    else:
        results.append(
            RuleResult("Version change", "not_fired", "tool version is the same as baseline")
        )

    # 4. Schema drift (check failing stage AND upstream ancestor stages)
    upstream_schema_hit: tuple[str, str] | None = None
    for s in run.bundle.stages:
        if s.name == failure.stage:
            break
        for line in run.lines(s.name):
            if _SCHEMA_LOG_RE.search(line.message):
                upstream_schema_hit = (s.name, line.message.strip())
                break
        if upstream_schema_hit:
            break

    schema_in_logs = bool(_SCHEMA_LOG_RE.search(log_blob) or _SCHEMA_LOG_RE.search(error_blob))
    if upstream_schema_hit:
        src_stage, src_msg = upstream_schema_hit
        results.append(
            RuleResult(
                "Schema drift",
                "fired",
                f"upstream stage '{src_stage}' logged: {src_msg}",
            )
        )
    elif schema_in_logs:
        results.append(RuleResult("Schema drift", "fired", "schema warning/mismatch found in logs"))
    elif has_logs:
        results.append(RuleResult("Schema drift", "not_fired", "no schema warning in logs"))
    else:
        results.append(RuleResult("Schema drift", "not_checkable", "stage logs missing"))

    # 5. Flaky
    retries = extra.get("retries")
    retry_in_logs = bool(_RETRY_LOG_RE.search(log_blob))
    if isinstance(retries, int) and retries > 0:
        results.append(RuleResult("Flaky", "fired", f"{retries} retries recorded"))
    elif retry_in_logs:
        results.append(RuleResult("Flaky", "fired", "retry attempts found in logs"))
    elif retries == 0:
        results.append(RuleResult("Flaky", "not_fired", "no retries recorded"))
    elif has_logs:
        results.append(RuleResult("Flaky", "not_fired", "no retries recorded in logs"))
    else:
        results.append(RuleResult("Flaky", "not_checkable", "retry count and logs unavailable"))

    return results
