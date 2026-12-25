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


def test_slow_run_surfaces_duration_bottleneck_diff(tmp_path: Path) -> None:
    for run_id, dur in (("linear__good", 60), ("linear__slow", 900)):
        d = tmp_path / run_id
        d.mkdir()
        (d / "run.json").write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "pipeline": "linear",
                    "started": "2026-12-20 14:00:00",
                    "stages": [{"name": "transform", "deps": [], "status": "success", "duration_s": dur}],
                }
            ),
            encoding="utf-8",
        )
    run = parser.load_run(tmp_path / "linear__slow")
    base = parser.load_run(tmp_path / "linear__good")
    rep = agent.explain_failure(run, base, llm=_DirectStubLLM({}))
    md = report_mod.render_markdown(rep)
    assert rep.suspected_cause is not None and "900" in rep.suspected_cause
    assert rep.confidence_label == "Medium"
    assert "duration_s" in md
    assert "60.0 -> 900.0" in md or "60 -> 900" in md
    assert "no differences found" not in md


def test_self_baseline_good_run_header_is_clear(tmp_path: Path) -> None:
    d = tmp_path / "linear__good"
    d.mkdir()
    (d / "run.json").write_text(
        json.dumps(
            {
                "run_id": "linear__good",
                "pipeline": "linear",
                "started": "2026-12-20 14:00:00",
                "stages": [{"name": "ingest", "deps": [], "status": "success", "duration_s": 40}],
            }
        ),
        encoding="utf-8",
    )
    run = parser.load_run(d)
    rep = agent.explain_failure(run, None, llm=_DirectStubLLM({}))
    md = report_mod.render_markdown(rep)
    assert rep.is_baseline_run is True
    assert "this run is the baseline; no failure detected." in md
    assert "no baseline found" not in md


def test_schema_drift_upstream_ancestor_and_flaky_rules_fire(tmp_path: Path) -> None:
    # schema_drift with upstream rename warning in ingest.log
    sd = tmp_path / "linear__schema_drift"
    (sd / "logs").mkdir(parents=True)
    (sd / "run.json").write_text(
        json.dumps(
            {
                "run_id": "linear__schema_drift",
                "pipeline": "linear",
                "stages": [
                    {"name": "ingest", "deps": [], "status": "success"},
                    {
                        "name": "validate",
                        "deps": ["ingest"],
                        "status": "failed",
                        "error": "schema check failed: expected 'amount' (float), column missing",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (sd / "logs" / "ingest.log").write_text(
        "2026-12-20 14:00:00 WARN column 'amount' renamed to 'amt'\n", encoding="utf-8"
    )
    (sd / "logs" / "validate.log").write_text(
        "2026-12-20 14:02:04 ERROR schema check failed: expected 'amount' (float), column missing\n",
        encoding="utf-8",
    )
    sd_run = parser.load_run(sd)
    sd_fail = stages.find_first_failure(stages.build_stage_table(sd_run), sd_run)
    assert sd_fail is not None
    sd_rules = {r.name: r for r in hypotheses.evaluate_rules(sd_run, None, sd_fail, [])}
    assert sd_rules["Schema drift"].status == "fired"
    assert "ingest" in sd_rules["Schema drift"].reason
    assert "renamed to 'amt'" in sd_rules["Schema drift"].reason
    assert agent.CLUE_PATTERN.search("WARN column 'amount' renamed to 'amt'")
    assert agent.CLUE_PATTERN.search("ERROR connection reset by peer, attempt 3 of 3")


@pytest.mark.parametrize(
    "log_line",
    [
        "2026-12-20 14:01:44 WARN could not acquire lock on orders",
        "2026-12-20 14:01:44 WARN blocked by run 14",
        "2026-12-20 14:01:44 WARN queued behind previous run",
    ],
)
def test_paraphrased_stall_logs_match_rule_and_clue_pattern(tmp_path: Path, log_line: str) -> None:
    d = tmp_path / "stall__para"
    (d / "logs").mkdir(parents=True)
    (d / "run.json").write_text(
        json.dumps(
            {
                "run_id": "stall__para",
                "pipeline": "stall",
                "stages": [{"name": "load", "deps": [], "status": "stalled", "duration_s": 60}],
            }
        ),
        encoding="utf-8",
    )
    (d / "logs" / "load.log").write_text(log_line + "\n", encoding="utf-8")
    parsed = parser.load_run(d)
    fail = stages.find_first_failure(stages.build_stage_table(parsed), parsed)
    assert fail is not None
    rules = {r.name: r for r in hypotheses.evaluate_rules(parsed, None, fail, [])}
    assert rules["Stall"].status == "fired"
    assert agent.CLUE_PATTERN.search(log_line)


def test_stall_confidence_requires_duration_outlier_for_high(tmp_path: Path) -> None:
    def _mk_stall(run_id: str, dur: float) -> parser.ParsedRun:
        d = tmp_path / run_id
        (d / "logs").mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "pipeline": "p",
                    "stages": [{"name": "load", "deps": [], "status": "stalled", "duration_s": dur}],
                }
            ),
            encoding="utf-8",
        )
        (d / "logs" / "load.log").write_text(
            "2026-12-20 14:01:44 WARN waiting on lock held by previous run\n",
            encoding="utf-8",
        )
        return parser.load_run(d)

    # Normal duration (60s vs 60s baseline) -> capped at Medium
    normal = _mk_stall("p__stall_normal", 60)
    chunks_n = chunker.chunk_run(normal)
    pool_n = agent.EvidencePool(diffs={}, chunks={chunks_n[0].chunk_id: chunks_n[0]})
    assert (
        agent.derive_confidence_label(
            insufficient_evidence=False,
            cited_ids=[chunks_n[0].chunk_id],
            pool=pool_n,
            failure_status="stalled",
            diff_items=[],
        )
        == "Medium"
    )

    # Duration outlier (warning/critical >= 2x baseline) -> High
    from app.models import DiffItem

    outlier_diff = DiffItem(
        stage="load", field="duration_s", baseline=60.0, current=900.0, severity="warning"
    )
    assert (
        agent.derive_confidence_label(
            insufficient_evidence=False,
            cited_ids=[chunks_n[0].chunk_id],
            pool=pool_n,
            failure_status="stalled",
            diff_items=[outlier_diff],
        )
        == "High"
    )
