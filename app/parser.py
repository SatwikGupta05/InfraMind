"""Load a run bundle from disk into parsed, typed pieces.

A bundle directory holds ``run.json`` (RunBundle), ``metrics.csv`` (one row per
stage) and per-stage log files. ``load_run`` reads all three and returns a
``ParsedRun``: the validated bundle, metrics keyed by stage, and parsed log
lines keyed by stage.

Log lines are expected as ``<timestamp> <LEVEL> <message>`` (what both
``lab.gen_runs`` and ``lab.real_adapter`` write). Lines that do not match keep
their text with level ``UNKNOWN`` and timestamp ``None`` instead of failing the
load, because real runner logs are not always tidy.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app.config import get_settings
from app.models import MetricRow, RunBundle, Stage

_LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s+"
    r"(?P<level>INFO|WARN|WARNING|ERROR|DEBUG|CRITICAL)\s+(?P<msg>.*)$"
)


@dataclass(frozen=True)
class LogLine:
    """One parsed log line."""

    line_no: int
    ts: datetime | None
    level: str
    message: str
    raw: str


@dataclass
class ParsedRun:
    """A run bundle loaded from disk."""

    run_id: str
    run_dir: Path
    bundle: RunBundle
    metrics: dict[str, MetricRow] = field(default_factory=dict)
    logs: dict[str, list[LogLine]] = field(default_factory=dict)
    log_files: dict[str, Path | None] = field(default_factory=dict)

    @property
    def stage_names(self) -> list[str]:
        return [stage.name for stage in self.bundle.stages]

    def lines(self, stage: str) -> list[LogLine]:
        return self.logs.get(stage, [])

    def level_counts(self, stage: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for line in self.logs.get(stage, []):
            counts[line.level] = counts.get(line.level, 0) + 1
        return counts

    def error_lines(self, stage: str) -> list[LogLine]:
        return [line for line in self.logs.get(stage, []) if line.level == "ERROR"]


def _parse_ts(raw: str) -> datetime | None:
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _normalize_level(level: str) -> str:
    if level == "WARNING":
        return "WARN"
    if level == "CRITICAL":
        return "ERROR"
    return level


def parse_log_text(text: str) -> list[LogLine]:
    """Parse raw log text into LogLine objects (1-based line numbers)."""
    lines: list[LogLine] = []
    for index, raw in enumerate(text.splitlines(), start=1):
        match = _LINE_RE.match(raw.rstrip("\r"))
        if match:
            lines.append(
                LogLine(
                    line_no=index,
                    ts=_parse_ts(match.group("ts")),
                    level=_normalize_level(match.group("level")),
                    message=match.group("msg"),
                    raw=raw,
                )
            )
        elif raw.strip():
            lines.append(
                LogLine(line_no=index, ts=None, level="UNKNOWN", message=raw.strip(), raw=raw)
            )
    return lines


def _read_metrics(path: Path) -> dict[str, MetricRow]:
    rows: dict[str, MetricRow] = {}
    if not path.is_file():
        return rows
    with path.open(encoding="utf-8", newline="") as handle:
        for raw in csv.DictReader(handle):
            cleaned = {k: (None if v == "" else v) for k, v in raw.items()}
            stage = cleaned.get("stage")
            if not stage:
                continue
            row = MetricRow.model_validate(cleaned)
            rows[stage] = row
    return rows


def _stage_log_path(run_dir: Path, stage: Stage) -> Path | None:
    """Resolve a stage's log file: explicit ``log_file`` first, then convention."""
    explicit = (stage.model_extra or {}).get("log_file")
    candidates = []
    if explicit:
        candidates.append(run_dir / explicit)
    candidates.append(run_dir / "logs" / f"{stage.name}.log")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_run(run_dir: str | Path) -> ParsedRun:
    """Load one bundle directory (run.json + metrics.csv + logs)."""
    run_dir = Path(run_dir)
    run_json = run_dir / "run.json"
    if not run_json.is_file():
        raise FileNotFoundError(f"run bundle has no run.json: {run_dir}")
    bundle = RunBundle.model_validate(json.loads(run_json.read_text(encoding="utf-8")))

    parsed = ParsedRun(
        run_id=bundle.run_id,
        run_dir=run_dir,
        bundle=bundle,
        metrics=_read_metrics(run_dir / "metrics.csv"),
    )
    for stage in bundle.stages:
        log_path = _stage_log_path(run_dir, stage)
        parsed.log_files[stage.name] = log_path
        if log_path is not None:
            parsed.logs[stage.name] = parse_log_text(
                log_path.read_text(encoding="utf-8", errors="replace")
            )
        else:
            parsed.logs[stage.name] = []
    return parsed


def load_run_by_id(run_id: str, runs_dir: str | Path | None = None) -> ParsedRun:
    """Load ``<runs_dir>/<run_id>`` (runs_dir defaults to settings.runs_dir)."""
    base = Path(runs_dir) if runs_dir is not None else get_settings().runs_dir
    return load_run(base / run_id)
