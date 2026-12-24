"""Command line entry point: analyze one run against a baseline.

Usage::

    python -m app.cli --run <run_id> [--baseline <run_id>] [--json|--text|--html]
                      [--out FILE] [--runs-dir DIR] [--k N] [--no-dense]

The command is a thin orchestrator:

    load run -> load baseline -> chunk run logs -> hybrid index -> explain -> report

``--baseline`` defaults to ``INFRAMIND_BASELINE`` / ``good_run``; if that
baseline directory does not exist the run is analyzed without a diff (a note is
printed to stderr). Exit codes: 0 ok, 2 for user-facing failures (unknown run,
model output rejected after retries, bad arguments).

Tests inject ``llm`` / ``embedder`` into ``main`` so the CLI can run offline.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, TextIO

from app import report as report_mod
from app.agent import ExplanationError, GeminiLLM, explain_failure
from app.chunker import chunk_run
from app.config import get_settings
from app.parser import load_run, resolve_baseline_id
from app.retrieve import HybridIndex


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Explain why a pipeline run failed, with citations.",
    )
    parser.add_argument("--run", required=True, help="run_id of the failed run (runs/<run_id>)")
    parser.add_argument(
        "--baseline",
        default=None,
        help="baseline run_id (default: INFRAMIND_BASELINE or good_run)",
    )
    parser.add_argument("--runs-dir", default=None, help="directory holding run bundles")
    parser.add_argument("--k", type=int, default=6, help="number of log chunks to retrieve")
    parser.add_argument(
        "--no-dense",
        action="store_true",
        help="keyword (BM25) retrieval only; skip embeddings (works offline)",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--json", action="store_true", help="print the report as JSON")
    group.add_argument("--text", action="store_true", help="print the report as plain text")
    group.add_argument(
        "--html",
        action="store_true",
        help="print a self-contained HTML report (single file, no external assets)",
    )
    parser.add_argument("--out", default=None, help="also write the rendered report to this file")
    return parser


def main(
    argv: list[str] | None = None,
    *,
    llm: Any | None = None,
    embedder: Any | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    args = build_parser().parse_args(argv)
    settings = get_settings()
    runs_dir = Path(args.runs_dir) if args.runs_dir else settings.runs_dir

    try:
        run = load_run(runs_dir / args.run)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=stderr)
        return 2

    baseline_id, baseline_path = resolve_baseline_id(
        run,
        runs_dir,
        explicit=args.baseline,
        fallback=settings.baseline_run,
    )
    baseline = None
    if args.baseline and baseline_path is None:
        print(f"error: baseline run bundle not found: {runs_dir / args.baseline}", file=stderr)
        return 2
    if baseline_path is not None:
        baseline = load_run(baseline_path)
    elif baseline_id:
        print(
            f"note: derived baseline '{baseline_id}' not found; continuing without a diff",
            file=stderr,
        )

    if baseline is not None and baseline.bundle.pipeline != run.bundle.pipeline:
        print(
            f"note: baseline pipeline '{baseline.bundle.pipeline}' differs from "
            f"'{run.bundle.pipeline}'",
            file=stderr,
        )

    if not args.no_dense and embedder is None:
        from app.embed import make_embedder

        embedder = make_embedder(settings)
    llm = llm if llm is not None else GeminiLLM()

    chunks = chunk_run(run)
    retriever = (
        HybridIndex.from_chunks(chunks, None if args.no_dense else embedder)
        if chunks
        else None
    )

    try:
        result = explain_failure(
            run, baseline, llm=llm, retriever=retriever, embedder=embedder, k=args.k
        )
    except ExplanationError as exc:
        print(
            f"error: model output rejected after retries (prompt_version={exc.prompt_version}): "
            f"{exc}",
            file=stderr,
        )
        return 2

    fmt = (
        "json" if args.json
        else "text" if args.text
        else "html" if args.html
        else "markdown"
    )
    rendered = report_mod.render(result, fmt)
    print(rendered, file=stdout)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"wrote {out_path}", file=stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
