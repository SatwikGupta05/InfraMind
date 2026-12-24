"""Stage table and first-failure detection for a parsed run.

``build_stage_table`` flattens a ParsedRun into ordered StageRows and applies
one rule from the v1 plan: once a stage is ``failed`` or ``stalled``, every
later stage gets ``effective_status = "skipped"`` even if the bundle recorded
something else (downstream effects are not the failure point).

``find_first_failure`` returns the first failed/stalled stage (the failure
point) or ``None`` when the run is clean.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.parser import ParsedRun

TERMINAL_STATUSES = ("failed", "stalled")


@dataclass(frozen=True)
class StageRow:
    """One row of the ordered stage table."""

    index: int
    name: str
    deps: tuple[str, ...]
    status: str
    effective_status: str
    duration_s: float | None
    tool_version: str | None
    error: str | None
    log_lines: int
    log_errors: int
    log_warnings: int
    log_file: str | None

    @property
    def is_failure_point(self) -> bool:
        return self.status in TERMINAL_STATUSES


@dataclass(frozen=True)
class FirstFailure:
    """The first stage that failed or stalled."""

    stage: str
    status: str
    error: str | None
    last_error_line: str | None
    log_lines: int
    index: int


def build_stage_table(parsed: ParsedRun) -> list[StageRow]:
    """Build the ordered stage table with effective statuses applied."""
    rows: list[StageRow] = []
    failed_seen = False
    for index, stage in enumerate(parsed.bundle.stages):
        is_terminal = stage.status in TERMINAL_STATUSES
        if failed_seen:
            effective = "skipped"
        else:
            effective = stage.status
        if is_terminal:
            failed_seen = True

        counts = parsed.level_counts(stage.name)
        log_path = parsed.log_files.get(stage.name)
        log_file = None
        if log_path is not None:
            try:
                log_file = log_path.relative_to(parsed.run_dir).as_posix()
            except ValueError:
                log_file = log_path.as_posix()
        rows.append(
            StageRow(
                index=index,
                name=stage.name,
                deps=tuple(stage.deps),
                status=stage.status,
                effective_status=effective,
                duration_s=stage.duration_s,
                tool_version=stage.tool_version,
                error=stage.error,
                log_lines=len(parsed.lines(stage.name)),
                log_errors=counts.get("ERROR", 0),
                log_warnings=counts.get("WARN", 0),
                log_file=log_file,
            )
        )
    return rows


def find_first_failure(table: list[StageRow], parsed: ParsedRun | None = None) -> FirstFailure | None:
    """Return the first failed/stalled stage, or ``None`` if the run is clean."""
    for row in table:
        if not row.is_failure_point:
            continue
        last_error_line = None
        if parsed is not None:
            errors = parsed.error_lines(row.name)
            if errors:
                last_error_line = errors[-1].message
        if last_error_line is None and row.error:
            # no log text to quote (e.g. logs missing): fall back to run.json's error
            last_error_line = row.error
        return FirstFailure(
            stage=row.name,
            status=row.status,
            error=row.error,
            last_error_line=last_error_line,
            log_lines=row.log_lines,
            index=row.index,
        )
    return None


def check_dependency_order(table: list[StageRow]) -> list[str]:
    """Return problems where a stage appears before one of its dependencies."""
    position = {row.name: row.index for row in table}
    problems: list[str] = []
    for row in table:
        for dep in row.deps:
            if dep not in position:
                problems.append(f"stage '{row.name}' depends on unknown stage '{dep}'")
            elif position[dep] > row.index:
                problems.append(f"stage '{row.name}' runs before its dependency '{dep}'")
    return problems


def failing_stage_name(table: list[StageRow]) -> str | None:
    """Convenience: name of the first failed/stalled stage, or ``None``."""
    for row in table:
        if row.is_failure_point:
            return row.name
    return None
