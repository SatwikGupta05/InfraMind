"""Tests for the self-contained HTML report (app/report_html.py) and --html CLI."""

from __future__ import annotations

import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import cli
from app.models import Citation, Finding, Report
from app.report_html import render_html
from app.embed import HashingEmbedder
from lab import gen_runs, real_adapter


class FakeLLM:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.responses.pop(0)


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


def _report() -> Report:
    return Report(
        run_id="oom_run",
        baseline_run_id="good_run",
        failure_point="transform",
        failure_status="failed",
        suspected_cause="transform ran out of memory <OOM>",
        confidence=0.8,
        insufficient_evidence=False,
        evidence_for=[
            Finding(claim="memory grew & kernel killed it",
                    citation_ids=["diff:transform:metrics.mem_mb", "oom_run:transform:1-5"]),
        ],
        evidence_against=[],
        ruled_out=[Finding(claim="tool version same",
                           citation_ids=["diff:transform:duration_s"])],
        missing_data=["none"],
        next_check="lower chunksize",
        citations=[
            Citation(id="diff:transform:metrics.mem_mb", kind="diff", stage="transform",
                     text="metrics.mem_mb: 2150.6 -> 8012.4 (critical)"),
            Citation(id="oom_run:transform:1-5", kind="log", stage="transform",
                     path="logs/transform.log", line=1,
                     text="ERROR MemoryError\n<script>alert(1)</script>"),
            Citation(id="diff:transform:duration_s", kind="diff", stage="transform",
                     text="duration_s: 120.7 -> 48.6 (info)"),
        ],
        generated_at=datetime(2026, 1, 15, 3, 0, 0, tzinfo=timezone.utc),
    )


def test_html_is_a_complete_self_contained_document() -> None:
    html = render_html(_report())
    assert html.lstrip().lower().startswith("<!doctype html>")
    assert '<meta charset="utf-8">' in html
    assert "<style>" in html and "</style>" in html
    assert html.count("<html") == 1 and html.count("</html>") == 1
    assert "</body>" in html
    # no external assets or scripts of any kind
    assert "<script" not in html.lower()
    assert "http://" not in html and "https://" not in html
    assert 'rel="stylesheet"' not in html and "<link" not in html
    assert "<img" not in html
    assert "<iframe" not in html.lower()


def test_html_contains_all_report_sections() -> None:
    html = render_html(_report())
    headings = re.findall(r"<h2>(.*?)</h2>", html)
    assert headings == ["Verdict", "Diff", "Evidence for", "Evidence against", "Ruled out",
                        "Missing data", "Next check", "Citations"]
    assert "<title>InfraMind report — oom_run</title>" in html
    assert "Baseline: good_run" in html
    assert "Failure point: transform" in html
    assert "Failure status: failed" in html
    assert "Suspected cause: transform ran out of memory &lt;OOM&gt;" in html
    assert "Confidence:" in html
    assert "memory grew &amp; kernel killed it" in html
    assert "lower chunksize" in html


def test_html_escapes_untrusted_text() -> None:
    html = render_html(_report())
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<OOM>" not in html and "&lt;OOM&gt;" in html


def test_citation_links_resolve_to_anchors() -> None:
    html = render_html(_report())
    hrefs = re.findall(r'href="#(.*?)"', html)
    anchors = set(re.findall(r'<li id="(.*?)"', html))
    assert hrefs and set(hrefs) <= anchors
    assert anchors == {"cite-1", "cite-2", "cite-3"}
    # each anchor shows the id, kind and resolved location / quote
    assert 'id="cite-2"' in html and "logs/transform.log:1" in html
    assert "diff @ <strong>transform</strong>" in html
    assert "metrics.mem_mb: 2150.6 -&gt; 8012.4 (critical)" in html


def test_unresolved_citation_is_marked() -> None:
    rep = _report().model_copy(update={
        "evidence_for": [Finding(claim="ghost claim", citation_ids=["no:such:id"])],
        "ruled_out": [],
    })
    html = render_html(rep)
    assert "(unresolved: no:such:id)" in html
    assert 'href="#' not in html  # nothing links to a citation that was not resolved


def test_abstain_and_clean_run_rendering() -> None:
    abstain = _report().model_copy(update={
        "suspected_cause": None, "confidence": None, "insufficient_evidence": True,
        "evidence_for": [], "ruled_out": [],
    })
    html = render_html(abstain)
    assert "Insufficient evidence — no cause asserted." in html
    assert "Suspected cause" not in html
    assert "Confidence: Low / insufficient" in html
    assert "Failure point (deterministic): transform (failed)" in html

    clean = Report(run_id="good_run", insufficient_evidence=False,
                   next_check="none: all stages succeeded")
    clean_html = render_html(clean)
    assert "No failing or stalled stage was detected in this run." in clean_html
    assert "Failure point: (none)" in clean_html


def test_empty_findings_and_no_citations_render_placeholders() -> None:
    rep = Report(run_id="x", failure_point="transform", failure_status="failed",
                 suspected_cause="c", confidence=0.5)
    html = render_html(rep)
    assert html.count('class="muted">(none)') >= 5  # findings x3, missing data, citations
    assert "(no citation)" not in html


def test_finding_without_citations_is_flagged() -> None:
    rep = Report(run_id="x", failure_point="transform", failure_status="failed",
                 suspected_cause="c", confidence=0.5,
                 evidence_for=[Finding(claim="bare claim", citation_ids=[])])
    assert "(no citation)" in render_html(rep)


# --------------------------------------------------------------------- CLI


def _answer() -> str:
    return json.dumps({
        "failure_point": "transform", "failure_status": "failed",
        "suspected_cause": "transform ran out of memory (exit 137)",
        "confidence": 0.86, "insufficient_evidence": False,
        "evidence_for": [{"claim": "memory 3.7x baseline",
                          "citation_ids": ["diff:transform:metrics.mem_mb"]}],
        "evidence_against": [], "ruled_out": [], "missing_data": [], "next_check": "x",
    })


def test_cli_html_flag_prints_html(runs_dir: Path) -> None:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--runs-dir", str(runs_dir), "--run", "oom_run", "--baseline", "good_run", "--html"],
        llm=FakeLLM([_answer()]), embedder=HashingEmbedder(dim=32),
        stdout=out, stderr=err,
    )
    assert code == 0, err.getvalue()
    html = out.getvalue()
    assert html.lstrip().startswith("<!doctype html>")
    assert "InfraMind report — oom_run" in html
    assert "diff @ <strong>transform</strong>" in html
    assert "metrics.mem_mb: 2150.6 -&gt; 8012.4" in html
    assert 'href="#cite-1"' in html
    assert "<script" not in html.lower()


def test_cli_html_out_writes_file(runs_dir: Path, tmp_path: Path) -> None:
    target = tmp_path / "report.html"
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--runs-dir",
            str(runs_dir),
            "--run",
            "oom_run",
            "--baseline",
            "good_run",
            "--html",
            "--out",
            str(target),
        ],
        llm=FakeLLM([_answer()]), embedder=HashingEmbedder(dim=32),
        stdout=out, stderr=err,
    )
    assert code == 0
    assert target.is_file()
    assert target.read_text(encoding="utf-8").strip() == out.getvalue().strip()
    assert 'href="#cite-' in target.read_text(encoding="utf-8")


def test_cli_html_is_mutually_exclusive_with_json_and_text(runs_dir: Path) -> None:
    for conflicting in ("--json", "--text"):
        with pytest.raises(SystemExit) as excinfo:
            cli.main(["--run", "oom_run", "--html", conflicting])
        assert excinfo.value.code == 2


def test_cli_html_abstain_path(runs_dir: Path) -> None:
    out, err = io.StringIO(), io.StringIO()
    abstain = json.dumps({
        "failure_point": "transform", "failure_status": "failed",
        "suspected_cause": None, "confidence": None, "insufficient_evidence": True,
        "evidence_for": [], "evidence_against": [], "ruled_out": [],
        "missing_data": ["stderr missing"], "next_check": "forward stderr",
    })
    code = cli.main(
        ["--runs-dir", str(runs_dir), "--run", "missing_evidence_run", "--html"],
        llm=FakeLLM([abstain]), embedder=HashingEmbedder(dim=32),
        stdout=out, stderr=err,
    )
    assert code == 0, err.getvalue()
    html = out.getvalue()
    assert "Insufficient evidence" in html
    assert "stderr missing" in html
    assert "Suspected cause" not in html
