"""Report quality & correctness tests covering baseline, diff, rules, citations, and rubric."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app import agent, chunker, hypotheses, parser, redact, report as report_mod, stages
from app.retrieve import HybridIndex
from lab import gen_runs


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("quality_runs")
    gen_runs.generate_all(target)
    return target


class _DirectStubLLM:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def generate(self, prompt: str) -> str:
        return json.dumps(self.payload)


def _assert_log_citations_match_exact_line(parsed: parser.ParsedRun, rep) -> None:
    """Open the file, jump to 1-based line number, assert quoted text is on that line."""
    for cite in rep.citations:
        if cite.kind != "log" or not cite.path or cite.line is None:
            continue
        log_path = parsed.run_dir / cite.path
        assert log_path.is_file(), f"missing cited log file: {log_path}"
        file_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        assert 1 <= cite.line <= len(file_lines), (
            f"citation line {cite.line} out of range (1..{len(file_lines)}) in {cite.path}"
        )
        actual_line = redact.redact_text(file_lines[cite.line - 1])
        assert (cite.text or "").strip() in actual_line, (
            f"off-by-one citation in {cite.path}:{cite.line}:\n"
            f"  quoted: {cite.text!r}\n"
            f"  actual: {actual_line!r}"
        )


def test_resolve_baseline_derives_pipeline_good_and_respects_override(tmp_path: Path) -> None:
    def _mk(run_id: str, pipeline: str, status: str = "success") -> Path:
        d = tmp_path / run_id
        d.mkdir(parents=True)
        (d / "run.json").write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "pipeline": pipeline,
                    "stages": [{"name": "deploy", "deps": [], "status": status}],
                }
            ),
            encoding="utf-8",
        )
        return d

    _mk("cicd__good", "cicd", "success")
    _mk("other_base", "cicd", "success")
    fail_dir = _mk("cicd__auth", "cicd", "failed")
    parsed = parser.load_run(fail_dir)

    name, path = parser.resolve_baseline_id(parsed, tmp_path, fallback="good_run")
    assert name == "cicd__good"
    assert path == tmp_path / "cicd__good"

    override_name, override_path = parser.resolve_baseline_id(
        parsed, tmp_path, explicit="other_base", fallback="good_run"
    )
    assert override_name == "other_base"
    assert override_path == tmp_path / "other_base"


def test_cicd_auth_exact_citation_line_rules_header_and_rubric(tmp_path: Path) -> None:
    # Build cicd__good and cicd__auth matching the real uploaded bundle structure.
    good_dir = tmp_path / "cicd__good"
    (good_dir / "logs").mkdir(parents=True)
    (good_dir / "run.json").write_text(
        json.dumps(
            {
                "run_id": "cicd__good",
                "pipeline": "cicd",
                "started": "2026-12-20 13:00:00",
                "stages": [
                    {
                        "name": "deploy",
                        "deps": [],
                        "status": "success",
                        "duration_s": 88,
                        "tool_version": "2.3.1",
                        "exit_code": 0,
                        "retries": 0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (good_dir / "logs" / "deploy.log").write_text(
        "2026-12-20 13:00:00 INFO deploy started\n2026-12-20 13:01:28 INFO deploy succeeded\n",
        encoding="utf-8",
    )

    auth_dir = tmp_path / "cicd__auth"
    (auth_dir / "logs").mkdir(parents=True)
    (auth_dir / "run.json").write_text(
        json.dumps(
            {
                "run_id": "cicd__auth",
                "pipeline": "cicd",
                "started": "2026-12-20 14:00:00",
                "stages": [
                    {
                        "name": "deploy",
                        "deps": [],
                        "status": "failed",
                        "duration_s": 88,
                        "tool_version": "2.3.1",
                        "exit_code": 1,
                        "retries": 0,
                        "error": "401 Unauthorized: token expired",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (auth_dir / "logs" / "deploy.log").write_text(
        "2026-12-20 14:05:50 INFO deploy started\n"
        "2026-12-20 14:05:50 ERROR 401 Unauthorized: token expired\n",
        encoding="utf-8",
    )

    run = parser.load_run(auth_dir)
    baseline = parser.load_run(good_dir)
    chunks = chunker.chunk_run(run)
    retriever = HybridIndex.from_chunks(chunks, None)

    llm = _DirectStubLLM(
        {
            "failure_point": "deploy",
            "failure_status": "failed",
            "suspected_cause": "The deploy authentication token expired (401 Unauthorized).",
            "confidence": 0.95,
            "insufficient_evidence": False,
            "evidence_for": [
                {
                    "claim": "Deploy returned 401 Unauthorized: token expired.",
                    "citation_ids": ["cicd__auth:deploy:1-2"],
                }
            ],
            "evidence_against": [],
            "ruled_out": [],
            "missing_data": [],
            "next_check": "Refresh the deployment token.",
        }
    )

    rep = agent.explain_failure(run, baseline, llm=llm, retriever=retriever, k=4)

    # 1. Baseline & header
    assert rep.baseline_run_id == "cicd__good"
    assert rep.run_started_at == "2026-12-20 14:00:00"

    # 2. Exact citation line number (line 2, NOT line 1!)
    assert len(rep.citations) == 1
    assert rep.citations[0].line == 2
    assert "401 Unauthorized: token expired" in (rep.citations[0].text or "")
    _assert_log_citations_match_exact_line(run, rep)

    # 3. Ruled-out contains all 5 rules with reasons
    ruled_text = "\n".join(f.claim for f in rep.ruled_out)
    assert "OOM: not fired, exit code is 1, not 137" in ruled_text
    assert "Stall: not fired, status is 'failed', not 'stalled'" in ruled_text
    assert "Version change: not fired, tool version is the same as baseline" in ruled_text
    assert "Schema drift: not fired, no schema warning in logs" in ruled_text
    assert "Flaky: not fired, no retries recorded" in ruled_text

    # 4. Rubric label, NO float confidence in rendered output
    assert rep.confidence_label == "High"
    md = report_mod.render_markdown(rep)
    txt = report_mod.render_text(rep)
    html = report_mod.render(rep, "html")
    for rendered in (md, txt, html):
        assert "High" in rendered
        assert "0.95" not in rendered
        assert not re.search(r"[Cc]onfidence:\s*0?\.\d+", rendered)
    assert "Run started: 2026-12-20 14:00:00" in md
    assert "Generated:" in md
    assert "## Diff" in md
    assert "## Ruled out" in md


def test_empty_diff_section_lists_checked_categories(tmp_path: Path) -> None:
    d = tmp_path / "same__run"
    d.mkdir()
    (d / "run.json").write_text(
        json.dumps(
            {
                "run_id": "same__run",
                "pipeline": "same",
                "started": "2026-12-20 10:00:00",
                "stages": [{"name": "a", "deps": [], "status": "success"}],
            }
        ),
        encoding="utf-8",
    )
    run = parser.load_run(d)
    rep = agent.explain_failure(run, run, llm=_DirectStubLLM({}))
    md = report_mod.render_markdown(rep)
    assert "## Diff" in md
    assert "no differences found" in md
    for category in ("tool versions", "config keys", "env var names", "resource limits", "row counts", "stage durations"):
        assert category in md


def test_rules_distinguish_not_checkable_from_not_fired(tmp_path: Path) -> None:
    d = tmp_path / "bare__fail"
    d.mkdir()
    (d / "run.json").write_text(
        json.dumps(
            {
                "run_id": "bare__fail",
                "stages": [{"name": "step", "deps": [], "status": "failed"}],
            }
        ),
        encoding="utf-8",
    )
    parsed = parser.load_run(d)
    table = stages.build_stage_table(parsed)
    failure = stages.find_first_failure(table, parsed)
    assert failure is not None

    results = {r.name: r for r in hypotheses.evaluate_rules(parsed, None, failure, [])}
    assert results["OOM"].status == "not_checkable"
    assert results["Version change"].status == "not_checkable"
    assert results["Schema drift"].status == "not_checkable"
    assert results["Flaky"].status == "not_checkable"
    assert results["Stall"].status == "not_fired"


def test_no_baseline_found_message_is_explicit(tmp_path: Path) -> None:
    d = tmp_path / "orphan__fail"
    d.mkdir()
    (d / "run.json").write_text(
        json.dumps(
            {
                "run_id": "orphan__fail",
                "pipeline": "orphan",
                "started": "2026-12-20 10:00:00",
                "stages": [{"name": "step", "deps": [], "status": "failed"}],
            }
        ),
        encoding="utf-8",
    )
    run = parser.load_run(d)
    derived, found = parser.resolve_baseline_id(run, tmp_path)
    assert derived == "orphan__good"
    assert found is None

    rep = agent.explain_failure(run, None, llm=_DirectStubLLM({}))
    md = report_mod.render_markdown(rep)
    txt = report_mod.render_text(rep)
    html = report_mod.render(rep, "html")
    for rendered in (md, txt, html):
        assert "no baseline found" in rendered
        assert "orphan__good" in rendered
        assert "explicit --baseline" in rendered


def test_existing_fault_bundles_have_exact_citations_and_ruled_out(runs_dir: Path) -> None:
    """Runs the invariant checks over every generated fault bundle from lab.gen_runs."""
    checked = 0
    for run_id in ("oom_run", "stall_run", "auth_run", "version_run", "schema_drift_run", "missing_evidence_run"):
        run_dir = runs_dir / run_id
        run = parser.load_run(run_dir)
        base = parser.load_run(runs_dir / "good_run")
        table = stages.build_stage_table(run)
        failure = stages.find_first_failure(table, run)
        assert failure is not None
        chunks = chunker.chunk_run(run)
        first_chunk = next((c for c in chunks if c.stage == failure.stage), None)
        if first_chunk is not None:
            pool = agent.EvidencePool(diffs={}, chunks={first_chunk.chunk_id: first_chunk})
            cite = pool.citation_for(first_chunk.chunk_id)
            log_path = run.run_dir / cite.path  # type: ignore[operator]
            file_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            actual = redact.redact_text(file_lines[(cite.line or 1) - 1])
            assert (cite.text or "").strip() in actual, f"{run_id}: {cite.text!r} not on line {cite.line}"
        rules = hypotheses.evaluate_rules(run, base, failure, [])
        assert len(rules) == 5
        checked += 1
    assert checked == 6
