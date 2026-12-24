"""Evaluation harness for InfraMind over the scenarios in evals/cases.yaml.

For every case the harness runs the real pipeline (parser -> chunker -> hybrid
index -> explain_failure) against the case's baseline and scores:

- stage accuracy        failure point + failure status match the scenario's truth
- cause accuracy        a cause is asserted (not abstained) and contains an expected keyword;
                        scored separately from the stage so a downstream symptom cannot pass
- citation precision    fraction of cited ids that resolve to a real log line / real diff item
                        and (at claim level) fraction of claims carrying a valid citation
- abstention            correct abstention rate: weak-evidence cases must abstain, other
                        failure cases must not
- false confidence rate fraction of weak-evidence cases where a cause was asserted anyway
- cost / latency        wall time per analysis, prompt/response characters and rough tokens
                        (chars/4); optional USD estimate when prices are passed

Ablations run the whole case set under four configurations:
    hybrid + gate, bm25_only + gate, hybrid + no_gate, bm25_only + no_gate
and write evals/results/summary.json and evals/results/summary.md.

CLI::

    python -m evals.run_evals [--runs-dir runs] [--out evals/results]
                              [--mode hybrid|bm25_only] [--k 6] [--ablate/--no-ablate]

The CLI uses live Gemini unless an llm/embedder is injected (tests do that).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from app import differ
from app.agent import explain_failure
from app.chunker import chunk_run
from app.config import get_settings
from app.models import Report
from app.parser import load_run
from app.retrieve import HybridIndex

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = PROJECT_ROOT / "evals" / "cases.yaml"
RESULTS_DIR = PROJECT_ROOT / "evals" / "results"

MODES = ("hybrid", "bm25_only")
GATE_SETTINGS = (True, False)


@dataclass
class CaseResult:
    case_id: str
    role: str
    mode: str
    gate: bool
    expected_stage: str | None
    expected_status: str | None
    expect_abstain: bool
    weak_evidence: bool
    failure_point: str | None
    failure_status: str | None
    abstained: bool
    suspected_cause: str | None
    confidence: float | None
    stage_correct: bool
    cause_correct: bool
    correct_abstention: bool
    false_confidence: bool
    citation_precision: float
    claims_total: int
    claims_with_valid_citation: int
    citations_total: int
    citations_valid: int
    llm_calls: int
    latency_s: float
    prompt_chars: int
    response_chars: int
    error: str | None = None

    @property
    def approx_input_tokens(self) -> int:
        return math.ceil(self.prompt_chars / 4)

    @property
    def approx_output_tokens(self) -> int:
        return math.ceil(self.response_chars / 4)


class CountingLLM:
    """Wrap an LLM to count calls and characters (and optionally time them)."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls = 0
        self.prompt_chars = 0
        self.response_chars = 0
        self.latency_s = 0.0

    def generate(self, prompt: str) -> str:
        self.calls += 1
        self.prompt_chars += len(prompt)
        started = time.perf_counter()
        response = self.inner.generate(prompt)
        self.latency_s += time.perf_counter() - started
        self.response_chars += len(response or "")
        return response


def load_cases(path: str | Path = CASES_PATH) -> list[dict[str, Any]]:
    """Load eval cases (the file is JSON-formatted YAML, so json is enough)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = data.get("cases") if isinstance(data, dict) else data
    if not cases:
        raise ValueError(f"no cases found in {path}")
    return list(cases)


def _citation_is_valid(citation, run_dir: Path, diff_ids: set[str]) -> bool:
    """A citation is valid when it points at a real diff item or a real log line."""
    if citation.kind == "diff":
        return citation.id in diff_ids
    if citation.kind == "log":
        if not citation.path or citation.line is None:
            return False
        log_path = run_dir / citation.path  # relative to the run directory
        if not log_path.is_file():
            return False
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return 1 <= citation.line <= len(lines)
    return False


def score_case(
    case: dict[str, Any],
    report: Report,
    *,
    run_dir: Path,
    diff_ids: set[str],
    mode: str,
    gate: bool,
    llm_tracker: CountingLLM,
    latency_s: float,
    error: str | None = None,
) -> CaseResult:
    expected_stage = case.get("expected_stage")
    expected_status = case.get("expected_status")
    expect_abstain = bool(case.get("expect_abstain", False))
    weak_evidence = bool(case.get("weak_evidence", False))
    role = case.get("role", "failure")

    stage_correct = (
        report.failure_point == expected_stage and report.failure_status == expected_status
    )
    abstained = bool(report.insufficient_evidence)
    cause_text = (report.suspected_cause or "").lower()
    keywords = [k.lower() for k in case.get("cause_keywords", [])]
    if role == "failure" and expect_abstain:
        cause_correct = abstained  # the only correct "cause" here is no cause at all
    elif role == "failure":
        cause_correct = (not abstained) and any(k in cause_text for k in keywords)
    else:
        cause_correct = not abstained  # clean run: no cause should be asserted
    correct_abstention = abstained if expect_abstain else (not abstained)
    false_confidence = bool(weak_evidence and not abstained)

    citations = report.citations
    valid = [c for c in citations if _citation_is_valid(c, run_dir, diff_ids)]
    claims = (
        report.evidence_for
        + report.evidence_against
        + [f for f in report.ruled_out if f.citation_ids]
    )
    citation_map = report.citation_map()
    valid_ids = {c.id for c in valid}
    claims_with_valid = [
        claim
        for claim in claims
        if claim.citation_ids and all(cid in valid_ids for cid in claim.citation_ids)
    ]
    if citations:
        precision = len(valid) / len(citations)
    elif claims:
        precision = 0.0 if not claims_with_valid else 1.0
    else:
        precision = 1.0

    return CaseResult(
        case_id=case["id"],
        role=role,
        mode=mode,
        gate=gate,
        expected_stage=expected_stage,
        expected_status=expected_status,
        expect_abstain=expect_abstain,
        weak_evidence=weak_evidence,
        failure_point=report.failure_point,
        failure_status=report.failure_status,
        abstained=abstained,
        suspected_cause=report.suspected_cause,
        confidence=report.confidence,
        stage_correct=stage_correct,
        cause_correct=cause_correct,
        correct_abstention=correct_abstention,
        false_confidence=false_confidence,
        citation_precision=precision,
        claims_total=len(claims),
        claims_with_valid_citation=len(claims_with_valid),
        citations_total=len(citations),
        citations_valid=len(valid),
        llm_calls=llm_tracker.calls,
        latency_s=round(latency_s, 4),
        prompt_chars=llm_tracker.prompt_chars,
        response_chars=llm_tracker.response_chars,
        error=error,
    )


def run_case(
    case: dict[str, Any],
    runs_dir: str | Path,
    *,
    llm: Any,
    embedder: Any | None = None,
    mode: str = "hybrid",
    gate: bool = True,
    k: int = 6,
    max_retries: int = 2,
) -> CaseResult:
    """Run one eval case end-to-end and score it."""
    runs_dir = Path(runs_dir)
    run_dir = runs_dir / case["id"]
    tracker = CountingLLM(llm)
    started = time.perf_counter()
    try:
        run = load_run(run_dir)
    except Exception as exc:
        return score_case(
            case,
            Report(run_id=case["id"], insufficient_evidence=False),
            run_dir=run_dir, diff_ids=set(), mode=mode, gate=gate, llm_tracker=tracker,
            latency_s=time.perf_counter() - started,
            error=f"{type(exc).__name__}: {exc}",
        )
    baseline_id = case.get("baseline")
    baseline = load_run(runs_dir / baseline_id) if baseline_id else None
    diff_ids: set[str] = set()
    if baseline is not None:
        diff_ids = {differ.diff_item_id(item) for item in differ.diff_runs(run, baseline)}

    chunks = chunk_run(run)
    index_embedder = embedder if mode == "hybrid" else None
    retriever = HybridIndex.from_chunks(chunks, index_embedder) if chunks else None
    error = None
    try:
        report = explain_failure(
            run,
            baseline,
            llm=tracker,
            retriever=retriever,
            embedder=index_embedder,
            k=k,
            max_retries=max_retries,
            abstention_gate=gate,
        )
    except Exception as exc:  # a failed case is scored as wrong, not a crash
        error = f"{type(exc).__name__}: {exc}"
        report = Report(run_id=case["id"], baseline_run_id=baseline_id,
                        insufficient_evidence=False)
    latency = time.perf_counter() - started
    return score_case(
        case,
        report,
        run_dir=run_dir,
        diff_ids=diff_ids,
        mode=mode,
        gate=gate,
        llm_tracker=tracker,
        latency_s=latency,
        error=error,
    )


def aggregate(results: list[CaseResult]) -> dict[str, Any]:
    """Aggregate metrics for one configuration (all results share mode+gate)."""
    if not results:
        return {}
    failure_cases = [r for r in results if r.role == "failure"]
    answerable = [r for r in failure_cases if not r.expect_abstain]
    weak = [r for r in results if r.weak_evidence]
    total_citations = sum(r.citations_total for r in results)
    valid_citations = sum(r.citations_valid for r in results)
    total_claims = sum(r.claims_total for r in results)
    valid_claims = sum(r.claims_with_valid_citation for r in results)

    def rate(hits: int, total: int) -> float | None:
        return round(hits / total, 4) if total else None

    return {
        "mode": results[0].mode,
        "gate": results[0].gate,
        "cases": len(results),
        "failure_cases": len(failure_cases),
        "answerable_cases": len(answerable),
        "weak_evidence_cases": len(weak),
        "stage_accuracy": rate(sum(r.stage_correct for r in results), len(results)),
        "cause_accuracy": rate(sum(r.cause_correct for r in answerable), len(answerable)),
        "correct_abstention_rate": rate(
            sum(r.correct_abstention for r in failure_cases), len(failure_cases)
        ),
        "false_confidence_rate": rate(sum(r.false_confidence for r in weak), len(weak)),
        "citation_precision": rate(valid_citations, total_citations),
        "claim_citation_precision": rate(valid_claims, total_claims),
        "citations_total": total_citations,
        "citations_valid": valid_citations,
        "claims_total": total_claims,
        "claims_with_valid_citation": valid_claims,
        "llm_calls": sum(r.llm_calls for r in results),
        "total_latency_s": round(sum(r.latency_s for r in results), 3),
        "mean_latency_s": round(sum(r.latency_s for r in results) / len(results), 3),
        "approx_input_tokens": sum(r.approx_input_tokens for r in results),
        "approx_output_tokens": sum(r.approx_output_tokens for r in results),
        "errors": [f"{r.case_id}: {r.error}" for r in results if r.error],
    }


def run_configuration(
    cases: Iterable[dict[str, Any]],
    runs_dir: str | Path,
    *,
    llm: Any,
    embedder: Any | None,
    mode: str,
    gate: bool,
    k: int = 6,
    delay_s: float = 0.0,
) -> list[CaseResult]:
    results: list[CaseResult] = []
    for index, case in enumerate(cases):
        if delay_s and index:
            time.sleep(delay_s)  # pace live API calls (free tier allows ~15 requests/min)
        results.append(
            run_case(case, runs_dir, llm=llm, embedder=embedder, mode=mode, gate=gate, k=k)
        )
    return results


def run_ablations(
    cases: Iterable[dict[str, Any]],
    runs_dir: str | Path,
    *,
    llm: Any,
    embedder: Any | None,
    k: int = 6,
    delay_s: float = 0.0,
) -> list[list[CaseResult]]:
    cases = list(cases)
    blocks: list[list[CaseResult]] = []
    for gate in GATE_SETTINGS:
        for mode in MODES:
            if mode == "hybrid" and embedder is None:
                continue
            blocks.append(
                run_configuration(cases, runs_dir, llm=llm, embedder=embedder,
                                  mode=mode, gate=gate, k=k, delay_s=delay_s)
            )
    return blocks


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def render_summary(results: list[CaseResult], summaries: list[dict[str, Any]]) -> str:
    """Render the markdown summary (per-case table + per-configuration metrics)."""
    lines: list[str] = ["# InfraMind eval summary", ""]
    seen_cases: list[str] = []
    for r in results:
        if r.case_id not in seen_cases:
            seen_cases.append(r.case_id)
    lines.append("Cases: " + ", ".join(f"`{cid}`" for cid in seen_cases))
    lines.append("")
    lines.append("## Per-case results")
    lines.append("")
    lines.append("| case | mode | gate | stage | cause | abstained | expected abstain | "
                 "false conf. | citations valid/total | latency s | llm calls |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    seen: set[tuple[str, str, bool]] = set()
    for r in results:
        key = (r.case_id, r.mode, r.gate)
        if key in seen:
            continue
        seen.add(key)
        lines.append(
            f"| {r.case_id} | {r.mode} | {'on' if r.gate else 'off'} | "
            f"{'yes' if r.stage_correct else 'NO'} | {'yes' if r.cause_correct else 'NO'} | "
            f"{'yes' if r.abstained else 'no'} | {'yes' if r.expect_abstain else 'no'} | "
            f"{'YES' if r.false_confidence else 'no'} | "
            f"{r.citations_valid}/{r.citations_total} | {r.latency_s:.2f} | {r.llm_calls} |"
        )
    lines.append("")
    lines.append("## Metrics by configuration (ablations)")
    lines.append("")
    lines.append("| mode | gate | stage acc | cause acc | abstention | false conf. | "
                 "citation precision | claim citation precision | mean latency s | "
                 "approx tokens in/out |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for s in summaries:
        lines.append(
            f"| {s['mode']} | {'on' if s['gate'] else 'off'} | {_pct(s['stage_accuracy'])} | "
            f"{_pct(s['cause_accuracy'])} | {_pct(s['correct_abstention_rate'])} | "
            f"{_pct(s['false_confidence_rate'])} | {_pct(s['citation_precision'])} | "
            f"{_pct(s['claim_citation_precision'])} | {s['mean_latency_s']:.2f} | "
            f"{s['approx_input_tokens']}/{s['approx_output_tokens']} |"
        )
    lines.append("")
    errors = [f"- {e}" for s in summaries for e in s.get("errors", [])]
    lines.append("## Errors")
    lines.extend(errors if errors else ["- (none)"])
    lines.append("")
    lines.append("## Metric definitions")
    lines.append("- stage accuracy: failure_point + failure_status equal the case's truth "
                 "(deterministic, so it should be 100%).")
    lines.append("- cause accuracy: over non-abstain failure cases — a cause is asserted and "
                 "contains one of the case's expected keywords.")
    lines.append("- correct abstention: weak-evidence cases abstain and other failure cases "
                 "do not; false confidence is a weak-evidence case that asserts a cause.")
    lines.append("- citation precision: cited ids resolving to a real log line (path exists, "
                 "line within the file) or a real diff item for that case.")
    lines.append("")
    return "\n".join(lines)


def write_results(
    blocks: list[list[CaseResult]], out_dir: str | Path = RESULTS_DIR
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    all_results = [r for block in blocks for r in block]
    summaries = [aggregate(block) for block in blocks]
    payload = {
        "cases": sorted({r.case_id for r in all_results}),
        "configurations": summaries,
        "results": [asdict(r) for r in all_results],
    }
    (out_dir / "summary.json").write_text(json.dumps(payload, indent=2) + "\n",
                                          encoding="utf-8")
    (out_dir / "summary.md").write_text(render_summary(all_results, summaries) + "\n",
                                        encoding="utf-8")
    return payload


def main(
    argv: list[str] | None = None,
    *,
    llm: Any | None = None,
    embedder: Any | None = None,
    stdout: Any | None = None,
) -> int:
    stdout = stdout or sys.stdout
    parser = argparse.ArgumentParser(description="Run the InfraMind evaluation harness")
    parser.add_argument("--runs-dir", default=None)
    parser.add_argument("--cases", default=str(CASES_PATH))
    parser.add_argument("--out", default=str(RESULTS_DIR))
    parser.add_argument("--mode", choices=list(MODES), default="hybrid")
    parser.add_argument("--k", type=int, default=6)
    parser.add_argument("--no-ablate", dest="ablate", action="store_false", default=True)
    parser.add_argument("--delay", type=float, default=0.0,
                        help="seconds to sleep between cases (pace live API calls)")
    args = parser.parse_args(argv)

    settings = get_settings()
    runs_dir = Path(args.runs_dir) if args.runs_dir else settings.runs_dir
    cases = load_cases(args.cases)

    if embedder is None and args.mode == "hybrid":
        from app.embed import make_embedder

        embedder = make_embedder(settings)
    if llm is None:
        from app.agent import GeminiLLM

        llm = GeminiLLM()

    if args.ablate:
        blocks = run_ablations(cases, runs_dir, llm=llm, embedder=embedder, k=args.k,
                               delay_s=args.delay)
    else:
        blocks = [run_configuration(cases, runs_dir, llm=llm, embedder=embedder,
                                    mode=args.mode, gate=True, k=args.k,
                                    delay_s=args.delay)]
    payload = write_results(blocks, args.out)
    for s in payload["configurations"]:
        print(
            f"{s['mode']:>9} gate={'on ' if s['gate'] else 'off'} "
            f"stage={_pct(s['stage_accuracy'])} cause={_pct(s['cause_accuracy'])} "
            f"abstention={_pct(s['correct_abstention_rate'])} "
            f"false_conf={_pct(s['false_confidence_rate'])} "
            f"cite_prec={_pct(s['citation_precision'])} "
            f"mean_latency={s['mean_latency_s']}s",
            file=stdout,
        )
    print(f"wrote {Path(args.out) / 'summary.json'} and summary.md", file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
