"""Chunk stage logs into retrievable passages with metadata.

Every chunk belongs to one stage of one run and remembers where it came from:
``run_id``, ``stage``, the stage's effective status, ``start_line`` /
``end_line`` (1-based, inclusive, in the original log file), per-level line
counts, the chunk's timestamp span, the log file path and a stable ``chunk_id``
(``<run_id>:<stage>:<start>-<end>``).

Text is redacted with ``app.redact`` before it is stored, so a chunk is safe to
index or send to an LLM. Line numbers always refer to the original file, even
when a line was redacted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.parser import LogLine, ParsedRun
from app.redact import redact_text
from app.stages import build_stage_table

DEFAULT_MAX_LINES = 20
DEFAULT_OVERLAP = 0


@dataclass(frozen=True)
class Chunk:
    """One redacted passage of a stage log."""

    chunk_id: str
    run_id: str
    stage: str
    status: str
    start_line: int
    end_line: int
    text: str
    level_counts: dict[str, int] = field(default_factory=dict)
    ts_start: datetime | None = None
    ts_end: datetime | None = None
    log_file: str | None = None

    @property
    def line_count(self) -> int:
        return self.end_line - self.start_line + 1

    def numbered_text(self) -> str:
        """Chunk text with original line numbers prefixed (for prompts/reports)."""
        start = self.start_line
        out = []
        for offset, line in enumerate(self.text.splitlines()):
            out.append(f"{start + offset:>4}| {line}")
        return "\n".join(out)


def _chunk_id(run_id: str, stage: str, start_line: int, end_line: int) -> str:
    return f"{run_id}:{stage}:{start_line}-{end_line}"


def _window_bounds(total: int, max_lines: int, overlap: int) -> list[tuple[int, int]]:
    """Return (first_index, last_index_exclusive) windows over ``total`` lines."""
    if total <= 0:
        return []
    max_lines = max(1, max_lines)
    overlap = max(0, min(overlap, max_lines - 1))
    step = max_lines - overlap
    bounds: list[tuple[int, int]] = []
    start = 0
    while start < total:
        end = min(start + max_lines, total)
        bounds.append((start, end))
        if end >= total:
            break
        start += step
    return bounds


def chunk_stage_log(
    lines: list[LogLine],
    *,
    run_id: str,
    stage: str,
    status: str,
    log_file: str | None = None,
    max_lines: int = DEFAULT_MAX_LINES,
    overlap: int = DEFAULT_OVERLAP,
) -> list[Chunk]:
    """Split one stage's parsed log lines into redacted chunks."""
    chunks: list[Chunk] = []
    for first, last in _window_bounds(len(lines), max_lines, overlap):
        window = lines[first:last]
        if not window:
            continue
        counts: dict[str, int] = {}
        for line in window:
            counts[line.level] = counts.get(line.level, 0) + 1
        stamps = [line.ts for line in window if line.ts is not None]
        start_line = window[0].line_no
        end_line = window[-1].line_no
        text = "\n".join(redact_text(line.raw) for line in window)
        chunks.append(
            Chunk(
                chunk_id=_chunk_id(run_id, stage, start_line, end_line),
                run_id=run_id,
                stage=stage,
                status=status,
                start_line=start_line,
                end_line=end_line,
                text=text,
                level_counts=counts,
                ts_start=min(stamps) if stamps else None,
                ts_end=max(stamps) if stamps else None,
                log_file=log_file,
            )
        )
    return chunks


def chunk_run(
    parsed: ParsedRun,
    *,
    max_lines: int = DEFAULT_MAX_LINES,
    overlap: int = DEFAULT_OVERLAP,
) -> list[Chunk]:
    """Chunk every stage log of a parsed run (stages in table order)."""
    chunks: list[Chunk] = []
    table = build_stage_table(parsed)
    for row in table:
        lines = parsed.lines(row.name)
        if not lines:
            continue
        chunks.extend(
            chunk_stage_log(
                lines,
                run_id=parsed.run_id,
                stage=row.name,
                status=row.effective_status,
                log_file=row.log_file,
                max_lines=max_lines,
                overlap=overlap,
            )
        )
    return chunks


def chunk_id_for(chunk: Chunk) -> str:
    """Citation id for a chunk (same as ``chunk.chunk_id``)."""
    return chunk.chunk_id
