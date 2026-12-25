"""Tests for report rendering (app/report.py) and the CLI (app/cli.py)."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import cli, report as report_mod
from app.embed import HashingEmbedder
from app.models import Citation, Finding, Report
from lab import gen_runs, real_adapter

ALL_RUNS = [
    "good_run", "schema_drift_run", "oom_run", "stall_run", "auth_run", "version_run",
    "missing_evidence_run", "real_good_run", "real_fail_run",
]


class FakeLLM:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.responses:
            raise AssertionError("FakeLLM ran out of scripted responses")
        return self.responses.pop(0)


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


def _oom_answer() -> str:
    return json.dumps({
        "failure_point": "transform", "failure_status": "failed",
        "suspected_cause": "transform ran out of memory and was killed (exit 137)",
        "confidence": 0.86, "insufficient_evidence": False,
        "evidence_for": [
            {"claim": "memory grew to 3.7x baseline",
             "citation_ids": ["diff:transform:metrics.mem_mb"]},
            {"claim": "kernel OOM killer terminated transform",
             "citation_ids": ["oom_run:transform:1-5"]},
        ],
        "evidence_against": [],
        "ruled_out": [{"claim": "same tool version as baseline",
                       "citation_ids": ["diff:transform:duration_s"]}],
        "missing_data": [], "next_check": "lower chunksize or raise the memory limit",
    })


def _abstain_answer() -> str:
    return json.dumps({
        "failure_point": "transform", "failure_status": "failed",
        "suspected_cause": None, "confidence": None, "insufficient_evidence": True,
        "evidence_for": [], "evidence_against": [], "ruled_out": [],
        "missing_data": ["transform stderr/traceback is missing from the logs"],
        "next_check": "re-run transform with stderr forwarded",
    })


def _run_cli(runs_dir: Path, args: list[str], responses: list[str] | None = None):
    out, err = io.StringIO(), io.StringIO()
    llm = FakeLLM(responses) if responses is not None else None
    code = cli.main(
        ["--runs-dir", str(runs_dir), *args],
        llm=llm,
        embedder=HashingEmbedder(dim=32),
        stdout=out,
        stderr=err,
    )
    return code, out.getvalue(), err.getvalue(), llm


def _sample_report() -> Report:
    return Report(
        run_id="oom_run",
        baseline_run_id="good_run",
        failure_point="transform",
        failure_status="failed",
        suspected_cause="transform ran out of memory",
        confidence=0.8,
        insufficient_evidence=False,
        evidence_for=[
            Finding(claim="memory grew", citation_ids=["diff:transform:metrics.mem_mb"]),
            Finding(claim="exit 137", citation_ids=["oom_run:transform:1-5"]),
        ],
        evidence_against=[],
        ruled_out=[Finding(claim="tool version same", citation_ids=["diff:transform:duration_s"])],
        missing_data=["none"],
        next_check="lower chunksize",
        citations=[
            Citation(id="diff:transform:metrics.mem_mb", kind="diff", stage="transform",
                     text="metrics.mem_mb: 2150.6 -> 8012.4 (critical)"),
            Citation(id="oom_run:transform:1-5", kind="log", stage="transform",
                     path="logs/transform.log", line=1, text="ERROR MemoryError: out of memory"),
            Citation(id="diff:transform:duration_s", kind="diff", stage="transform",
                     text="duration_s: 120.7 -> 48.6 (info)"),
        ],
        generated_at=datetime(2026, 1, 15, 3, 0, 0, tzinfo=timezone.utc),
    )


# ------------------------------------------------------------------ report


def test_markdown_layout_is_fixed() -> None:
    text = report_mod.render_markdown(_sample_report())
    headings = [line for line in text.splitlines() if line.startswith("#")]
    assert headings == [
        "# InfraMind report — oom_run",
        "## Verdict",
        "## Diff",
        "## Evidence for",
        "## Evidence against",
        "## Ruled out",
        "## Missing data",
        "## Next check",
        "## Citations",
    ]
    assert "- Baseline: good_run" in text
    assert "- Failure point: transform" in text
    assert "- Failure status: failed" in text
    assert "- Suspected cause: transform ran out of memory" in text
    assert "- Confidence: High" in text
    # every claim shows its resolved citation with file:line and quoted text
    assert "logs/transform.log:1" in text
    assert '"ERROR MemoryError: out of memory"' in text
    assert "diff @ transform: metrics.mem_mb: 2150.6 -> 8012.4 (critical)" in text


def test_markdown_abstain_report_has_no_cause() -> None:
    rep = _sample_report().model_copy(update={
        "suspected_cause": None, "confidence": None, "insufficient_evidence": True,
        "evidence_for": [], "ruled_out": [],
    })
    text = report_mod.render_markdown(rep)
    assert "Insufficient evidence" in text
    assert "Suspected cause" not in text
    assert "Confidence: Low / insufficient" in text
    assert "Failure point (deterministic): transform (failed)" in text
    assert "## Evidence for\n- (none)" in text


def test_markdown_clean_run_report() -> None:
    rep = Report(run_id="good_run", insufficient_evidence=False,
                 next_check="none: all stages succeeded")
    text = report_mod.render_markdown(rep)
    assert "No failing or stalled stage was detected" in text
    assert "- Failure point: (none)" in text


def test_unresolved_citation_is_visible() -> None:
    rep = _sample_report().model_copy(update={
        "evidence_for": [Finding(claim="ghost claim", citation_ids=["no:such:id"])],
    })
    text = report_mod.render_markdown(rep)
    assert "[no:such:id] (unresolved: no:such:id)" in text


def test_every_claim_in_rendered_report_points_at_evidence() -> None:
    rep = _sample_report()
    text = report_mod.render_markdown(rep)
    for finding in rep.evidence_for + rep.ruled_out:
        assert finding.claim in text
        for cid in finding.citation_ids:
            assert f"[{cid}]" in text
    assert "(unresolved" not in text


def test_text_and_json_renderings() -> None:
    rep = _sample_report()
    plain = report_mod.render_text(rep)
    assert plain.splitlines()[0] == "InfraMind report - oom_run"
    assert "suspected cause: transform ran out of memory" in plain
    assert "confidence: High" in plain
    parsed = json.loads(report_mod.render_json(rep))
    assert parsed["run_id"] == "oom_run" and parsed["failure_point"] == "transform"
    assert Report.model_validate(parsed) == rep
    assert report_mod.render(rep, "markdown") == report_mod.render_markdown(rep)
    with pytest.raises(ValueError):
        report_mod.render(rep, "pdf")
    html = report_mod.render(rep, "html")
    assert html.lstrip().lower().startswith("<!doctype html>")


# --------------------------------------------------------------------- CLI


def test_cli_prints_cited_markdown_report(runs_dir: Path) -> None:
    code, out, err, llm = _run_cli(
        runs_dir, ["--run", "oom_run", "--baseline", "good_run"], [_oom_answer()]
    )
    assert code == 0
    assert "# InfraMind report — oom_run" in out
    assert "- Suspected cause: transform ran out of memory and was killed (exit 137)" in out
    assert "- Confidence: High" in out
    assert "logs/transform.log:5" in out
    assert "diff @ transform: metrics.mem_mb: 2150.6 -> 8012.4" in out
    assert "error:" not in err
    assert llm is not None and len(llm.prompts) == 1


def test_cli_json_output_is_a_valid_report(runs_dir: Path) -> None:
    code, out, err, _ = _run_cli(
        runs_dir, ["--run", "oom_run", "--baseline", "good_run", "--json"], [_oom_answer()]
    )
    assert code == 0
    parsed = json.loads(out)
    rep = Report.model_validate(parsed)
    assert rep.run_id == "oom_run" and rep.failure_point == "transform"
    assert rep.citation_map()["oom_run:transform:1-5"].kind == "log"


def test_cli_text_output(runs_dir: Path) -> None:
    code, out, _, _ = _run_cli(
        runs_dir, ["--run", "oom_run", "--baseline", "good_run", "--text"], [_oom_answer()]
    )
    assert code == 0
    assert out.startswith("InfraMind report - oom_run")
    assert "evidence for:" in out


def test_cli_out_writes_file(runs_dir: Path, tmp_path: Path) -> None:
    target = tmp_path / "out" / "report.md"
    code, out, err, _ = _run_cli(
        runs_dir,
        ["--run", "oom_run", "--baseline", "good_run", "--out", str(target)],
        [_oom_answer()],
    )
    assert code == 0
    assert target.is_file()
    assert target.read_text(encoding="utf-8").strip() == out.strip()
    assert f"wrote {target}" in err


def test_cli_unknown_run_is_user_error(runs_dir: Path) -> None:
    code, out, err, _ = _run_cli(runs_dir, ["--run", "nope_run"], [])
    assert code == 2
    assert "error:" in err and "nope_run" in err
    assert out == ""


def test_cli_missing_explicit_baseline_is_user_error(runs_dir: Path) -> None:
    code, _, err, _ = _run_cli(runs_dir, ["--run", "oom_run", "--baseline", "missing_base"],
                               [_oom_answer()])
    assert code == 2
    assert "missing_base" in err


def test_cli_missing_default_baseline_continues_without_diff(
    tmp_path: Path, runs_dir: Path
) -> None:
    only = tmp_path / "only_oom"
    (only / "oom_run").mkdir(parents=True)
    for name in ("run.json", "metrics.csv"):
        (only / "oom_run" / name).write_bytes((runs_dir / "oom_run" / name).read_bytes())
    (only / "oom_run" / "logs").mkdir()
    for log in (runs_dir / "oom_run" / "logs").iterdir():
        (only / "oom_run" / "logs" / log.name).write_bytes(log.read_bytes())
    answer = json.dumps({
        "failure_point": "transform", "failure_status": "failed",
        "suspected_cause": "OOM kill (exit 137)", "confidence": 0.7,
        "insufficient_evidence": False,
        "evidence_for": [{"claim": "exit 137 in log", "citation_ids": ["oom_run:transform:1-5"]}],
        "evidence_against": [], "ruled_out": [], "missing_data": [], "next_check": "x",
    })
    code, out, err, llm = _run_cli(only, ["--run", "oom_run", "--no-dense"], [answer])
    assert code == 0
    assert "derived baseline 'orders_etl__good' not found" in err
    assert "- Baseline: no baseline found (checked: orders_etl__good, explicit --baseline)" in out
    assert "## Diff\n- no baseline found (checked: orders_etl__good, explicit --baseline)" in out
    assert "diff:" not in llm.prompts[0]


def test_cli_abstain_report(runs_dir: Path) -> None:
    code, out, _, _ = _run_cli(runs_dir, ["--run", "missing_evidence_run"], [_abstain_answer()])
    assert code == 0
    assert "Insufficient evidence" in out
    assert "transform stderr/traceback is missing" in out
    assert "Suspected cause" not in out


def test_cli_explanation_error_is_user_error(runs_dir: Path) -> None:
    code, out, err, _ = _run_cli(runs_dir, ["--run", "oom_run"], ["garbage", "junk", "nope"])
    assert code == 2
    assert "prompt_version=explain-v1" in err
    assert "error: model output rejected" in err
    assert out == ""


def test_cli_baseline_pipeline_mismatch_note(runs_dir: Path) -> None:
    answer = json.dumps({
        "failure_point": "load", "failure_status": "failed",
        "suspected_cause": "auth 401", "confidence": 0.6, "insufficient_evidence": False,
        "evidence_for": [{"claim": "401", "citation_ids": ["auth_run:load:1-3"]}],
        "evidence_against": [], "ruled_out": [], "missing_data": [], "next_check": "x",
    })
    code, out, err, _ = _run_cli(runs_dir, ["--run", "auth_run", "--baseline", "real_good_run"],
                                 [answer])
    assert code == 0
    assert "differs from" in err


def test_cli_real_run_end_to_end(runs_dir: Path) -> None:
    answer = json.dumps({
        "failure_point": "Run tests", "failure_status": "failed",
        "suspected_cause": "pytest setup error: ValueError general_names must be a non-empty list",
        "confidence": 0.75, "insufficient_evidence": False,
        "evidence_for": [{"claim": "ValueError in summary",
                          "citation_ids": ["real_fail_run:Run tests:81-100"]}],
        "evidence_against": [], "ruled_out": [], "missing_data": [], "next_check": "pin deps",
    })
    code, out, err, _ = _run_cli(
        runs_dir, ["--run", "real_fail_run", "--baseline", "real_good_run", "--no-dense"],
        [answer],
    )
    assert code == 0, err
    assert "# InfraMind report — real_fail_run" in out
    assert "- Failure point: Run tests" in out
    assert "logs/04_run_tests.log:95" in out


def test_cli_k_limits_retrieved_chunks(runs_dir: Path) -> None:
    answer = json.dumps({
        "failure_point": "Run tests", "failure_status": "failed",
        "suspected_cause": "ValueError general_names must be a non-empty list", "confidence": 0.7,
        "insufficient_evidence": False,
        "evidence_for": [{"claim": "ValueError in summary",
                          "citation_ids": ["real_fail_run:Run tests:81-100"]}],
        "evidence_against": [], "ruled_out": [], "missing_data": [], "next_check": "pin deps",
    })
    code, _, _, llm = _run_cli(runs_dir, ["--run", "real_fail_run", "--baseline",
                                          "real_good_run", "--no-dense", "--k", "2"], [answer])
    assert code == 0
    # the prompt lists at most k chunk ids for that run
    prompt = llm.prompts[0]
    assert 1 <= prompt.count("[real_fail_run:") <= 2
    assert "[real_fail_run:Run tests:81-100]" in prompt
