"""Tests for the evaluation harness (evals/run_evals.py), offline with a stub LLM."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest

from app.models import Citation, Finding, Report
from evals import run_evals
from lab import gen_runs, real_adapter

# real_good_run is the baseline of real_fail_run, not an eval case
CASE_IDS = [
    "good_run", "schema_drift_run", "oom_run", "stall_run", "auth_run", "version_run",
    "missing_evidence_run", "real_fail_run",
]

_STAGE_RE = re.compile(r"^- stage=(.+?) status=(\w+)\s*$", re.MULTILINE)
_DIFF_RE = re.compile(r"^\[(diff:[^\]]+)\] stage=(.+?) field=(\S+) severity=(\w+)", re.MULTILINE)
_CHUNK_RE = re.compile(r"^\[([^\]]+)\] stage=(.+?) status=\w+ lines=\d+-\d+\s*$", re.MULTILINE)


class StubLLM:
    """Deterministic offline LLM: answers from the first failure + a clue in the prompt.

    Cause text = the cited chunk/diff text, so keyword-based cause accuracy can be
    exercised end-to-end. It never abstains on its own — the abstention gate and the
    false-confidence ablation are tested against this honest-but-guessing stub.
    """

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        stage_match = _STAGE_RE.search(prompt)
        assert stage_match, "prompt is missing the FIRST FAILURE line"
        stage, status = stage_match.group(1), stage_match.group(2)

        clue_diff = None
        for diff_id, diff_stage, field, severity in _DIFF_RE.findall(prompt):
            if severity == "info":
                continue
            if field in ("tool_version", "duration_s", "metrics.mem_mb", "metrics.cpu_pct") \
                    or field.startswith("config."):
                clue_diff = (diff_id, field, diff_stage)
                break

        chunks = list(_CHUNK_RE.finditer(prompt))
        def _body(match) -> str:
            body = []
            for line in prompt[match.end():].lstrip("\n").splitlines():
                if not line.strip():
                    break
                body.append(line.strip())
            return " ".join(body).strip()

        chosen_chunk = None
        chosen_text = ""
        for match in chunks:
            if match.group(2) == stage:
                chosen_chunk, chosen_text = match.group(1), _body(match)
                break
        if chosen_chunk is None and chunks:
            chosen_chunk, chosen_text = chunks[0].group(1), _body(chunks[0])

        citation_ids = []
        if clue_diff:
            citation_ids.append(clue_diff[0])
        if chosen_chunk:
            citation_ids.append(chosen_chunk)
        if not citation_ids:
            # nothing in the prompt: produce a deliberately invalid answer
            return json.dumps({"failure_point": stage, "failure_status": status,
                               "suspected_cause": "stub", "confidence": 0.5,
                               "insufficient_evidence": False,
                               "evidence_for": [{"claim": "x", "citation_ids": ["bogus"]}],
                               "evidence_against": [], "ruled_out": [], "missing_data": [],
                               "next_check": "none"})
        cause = (chosen_text or "diff evidence").replace('"', "'")[:1500]
        return json.dumps({
            "failure_point": stage,
            "failure_status": status,
            "suspected_cause": f"stub cause: {cause}",
            "confidence": 0.75,
            "insufficient_evidence": False,
            "evidence_for": [{"claim": "stub claim from shown evidence",
                              "citation_ids": citation_ids}],
            "evidence_against": [],
            "ruled_out": [],
            "missing_data": [],
            "next_check": "stub next check",
        })


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("eval_runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


@pytest.fixture(scope="module")
def cases() -> list[dict]:
    return run_evals.load_cases()


# ----------------------------------------------------------------- ordering


def test_cases_file_lists_all_scenarios(cases: list[dict]) -> None:
    ids = [c["id"] for c in cases]
    assert sorted(ids) == sorted(CASE_IDS)
    assert ids[0] == "good_run"
    by_id = {c["id"]: c for c in cases}
    assert by_id["good_run"]["expected_stage"] is None
    assert by_id["oom_run"]["expected_stage"] == "transform"
    assert by_id["stall_run"]["expected_status"] == "stalled"
    assert by_id["missing_evidence_run"]["expect_abstain"] is True
    assert by_id["missing_evidence_run"]["weak_evidence"] is True
    assert by_id["real_fail_run"]["baseline"] == "real_good_run"
    for case in cases:
        if case["role"] == "failure" and not case["expect_abstain"]:
            assert case["cause_keywords"], case["id"]


# --------------------------------------------------------------- one case


def test_run_case_scores_a_correct_answer(runs_dir: Path, cases) -> None:
    case = next(c for c in cases if c["id"] == "oom_run")
    result = run_evals.run_case(case, runs_dir, llm=StubLLM(), mode="bm25_only", gate=True)
    assert result.error is None
    assert result.stage_correct and result.failure_point == "transform"
    assert result.failure_status == "failed"
    assert result.cause_correct and not result.abstained
    assert result.correct_abstention is True
    assert result.false_confidence is False
    assert result.citation_precision == 1.0
    assert result.citations_total >= 1
    assert result.claims_total >= 1
    assert result.llm_calls == 1
    assert result.latency_s >= 0
    assert result.prompt_chars > 1000 and result.response_chars > 10
    assert result.approx_input_tokens == -(-result.prompt_chars // 4)


def test_gate_on_abstains_on_missing_evidence(runs_dir: Path, cases) -> None:
    case = next(c for c in cases if c["id"] == "missing_evidence_run")
    result = run_evals.run_case(case, runs_dir, llm=StubLLM(), mode="bm25_only", gate=True)
    assert result.abstained is True
    assert result.false_confidence is False
    assert result.correct_abstention is True
    assert result.failure_point == "transform" and result.stage_correct
    assert result.suspected_cause is None


def test_gate_off_shows_false_confidence_ablation(runs_dir: Path, cases) -> None:
    case = next(c for c in cases if c["id"] == "missing_evidence_run")
    result = run_evals.run_case(case, runs_dir, llm=StubLLM(), mode="bm25_only", gate=False)
    assert result.abstained is False
    assert result.false_confidence is True
    assert result.correct_abstention is False
    assert result.cause_correct is False
    assert result.suspected_cause is not None
    assert result.stage_correct  # the deterministic stage is still right


def test_missing_bundle_is_recorded_as_case_error(tmp_path: Path, cases) -> None:
    case = _case(id="no_such_run")
    result = run_evals.run_case(case, tmp_path, llm=StubLLM(), mode="bm25_only")
    assert result.error is not None and "FileNotFoundError" in result.error
    assert result.stage_correct is False
    assert result.llm_calls == 0


def test_clean_case_makes_no_llm_call(runs_dir: Path, cases) -> None:
    case = next(c for c in cases if c["id"] == "good_run")
    stub = StubLLM()
    result = run_evals.run_case(case, runs_dir, llm=stub, mode="bm25_only", gate=True)
    assert result.llm_calls == 0 and stub.prompts == []
    assert result.stage_correct and result.correct_abstention and not result.false_confidence
    assert result.citations_total == 0 and result.citation_precision == 1.0


# ------------------------------------------------------------ scoring unit


def _case(**over):
    base = {
        "id": "x", "role": "failure", "baseline": None, "expected_stage": "transform",
        "expected_status": "failed", "cause_keywords": ["memory"],
        "expect_abstain": False, "weak_evidence": False,
    }
    base.update(over)
    return base


def test_citation_precision_penalises_fabricated_or_out_of_range_citations(
    runs_dir: Path,
) -> None:
    tracker = run_evals.CountingLLM(StubLLM())
    report = Report(
        run_id="oom_run",
        failure_point="transform",
        failure_status="failed",
        suspected_cause="memory blow up",
        confidence=0.9,
        evidence_for=[Finding(claim="c1", citation_ids=["diff:x", "logs/transform.log:9999"])],
        citations=[
            Citation(id="diff:transform:metrics.mem_mb", kind="diff", stage="transform"),
            Citation(id="diff:transform:status", kind="diff", stage="transform"),
            Citation(id="logs/transform.log:9999", kind="log", stage="transform",
                     path="logs/transform.log", line=9999),
            Citation(id="logs/nope.log:1", kind="log", stage="transform",
                     path="logs/nope.log", line=1),
        ],
    )
    result = run_evals.score_case(
        _case(id="oom_run"), report, run_dir=runs_dir / "oom_run",
        diff_ids={"diff:transform:metrics.mem_mb"},
        mode="bm25_only", gate=True, llm_tracker=tracker, latency_s=0.1,
    )
    assert result.citations_total == 4 and result.citations_valid == 1
    assert result.citation_precision == 0.25
    assert result.claims_total == 1 and result.claims_with_valid_citation == 0
    assert result.stage_correct and result.cause_correct


def test_cause_accuracy_requires_keyword_and_non_abstain() -> None:
    tracker = run_evals.CountingLLM(StubLLM())
    report = Report(run_id="x", failure_point="validate", failure_status="failed",
                    suspected_cause="something unrelated", confidence=0.5)
    result = run_evals.score_case(_case(), report, run_dir=Path("."), diff_ids=set(),
                                  mode="bm25_only", gate=True, llm_tracker=tracker,
                                  latency_s=0.0)
    assert result.stage_correct is False
    assert result.cause_correct is False


# --------------------------------------------------------- full harness run


def test_ablation_run_and_artifacts(runs_dir: Path, tmp_path: Path, capsys) -> None:
    out_dir = tmp_path / "results"
    code = run_evals.main(
        ["--runs-dir", str(runs_dir), "--out", str(out_dir), "--mode", "bm25_only"],
        llm=StubLLM(),
        embedder=None,
    )
    assert code == 0
    payload = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert payload["cases"] == sorted(CASE_IDS)
    configs = {(c["mode"], c["gate"]): c for c in payload["configurations"]}
    assert set(configs) == {("bm25_only", True), ("bm25_only", False)}

    gated = configs[("bm25_only", True)]
    assert gated["stage_accuracy"] == 1.0
    assert gated["cause_accuracy"] == 1.0
    assert gated["correct_abstention_rate"] == 1.0
    assert gated["false_confidence_rate"] == 0.0
    assert gated["citation_precision"] == 1.0
    assert gated["claims_with_valid_citation"] == gated["claims_total"]
    assert gated["errors"] == []
    assert gated["llm_calls"] == 7  # every failure case calls the LLM once; clean run skips
    assert gated["approx_input_tokens"] > 0 and gated["approx_output_tokens"] > 0

    ungated = configs[("bm25_only", False)]
    assert ungated["false_confidence_rate"] == 1.0  # missing_evidence_run asserts a cause
    assert ungated["correct_abstention_rate"] == round(6 / 7, 4)

    markdown = (out_dir / "summary.md").read_text(encoding="utf-8")
    assert "# InfraMind eval summary" in markdown
    assert "| case | mode | gate | stage |" in markdown
    assert "## Metrics by configuration (ablations)" in markdown
    assert "bm25_only" in markdown
    per_case = payload["results"]
    assert len(per_case) == 16  # 8 cases x 2 configurations
    assert all(r["mode"] == "bm25_only" for r in per_case)
    stdout = capsys.readouterr().out
    assert "stage=100.0%" in stdout and "wrote" in stdout


def test_hybrid_ablation_includes_all_four_configs(runs_dir: Path, cases) -> None:
    blocks = run_evals.run_ablations(
        cases, runs_dir, llm=StubLLM(), embedder=None
    )
    assert {(b[0].mode, b[0].gate) for b in blocks} == {("bm25_only", True), ("bm25_only", False)}


def test_aggregate_handles_empty() -> None:
    assert run_evals.aggregate([]) == {}


def test_write_results_serialises_dataclasses(tmp_path: Path) -> None:
    tracker = run_evals.CountingLLM(StubLLM())
    case = _case()
    result = run_evals.score_case(
        case, Report(run_id="x", failure_point="transform", failure_status="failed",
                     suspected_cause="memory", confidence=0.4),
        run_dir=Path("."), diff_ids=set(), mode="bm25_only", gate=True,
        llm_tracker=tracker, latency_s=0.0,
    )
    payload = run_evals.write_results([[result]], tmp_path / "out")
    assert payload["configurations"][0]["cases"] == 1
    saved = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert saved["results"][0]["case_id"] == "x"
    assert (tmp_path / "out" / "summary.md").is_file()
