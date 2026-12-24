"""Tests for the cited explanation step (app/agent.py, app/prompts.py)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from app import agent, chunker, differ, parser, prompts, stages
from app.agent import ExplanationError, GeminiLLM, LLMAnswer, explain_failure
from app.models import Report
from app.retrieve import HybridIndex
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


@pytest.fixture(scope="module")
def indexes(runs_dir: Path) -> dict[str, HybridIndex]:
    return {
        run_id: HybridIndex.from_chunks(chunker.chunk_run(parser.load_run(runs_dir / run_id)))
        for run_id in ALL_RUNS
    }


def _answer(**overrides) -> str:
    base = {
        "failure_point": "transform",
        "failure_status": "failed",
        "suspected_cause": "transform ran out of memory while processing a large chunk",
        "confidence": 0.82,
        "insufficient_evidence": False,
        "evidence_for": [
            {
                "claim": "transform memory was 3.7x the baseline and the kernel killed it",
                "citation_ids": ["diff:transform:metrics.mem_mb", "oom_run:transform:1-5"],
            }
        ],
        "evidence_against": [],
        "ruled_out": [
            {"claim": "tool version unchanged from baseline",
             "citation_ids": ["diff:transform:duration_s"]}
        ],
        "missing_data": [],
        "next_check": "lower transform chunksize or raise the container memory limit",
    }
    base.update(overrides)
    return json.dumps(base)


def _explain(runs_dir: Path, indexes: dict[str, HybridIndex], run_id: str,
             responses: list[str], baseline_id: str = "good_run", **kwargs) -> tuple[Report, FakeLLM]:
    llm = FakeLLM(responses)
    report = explain_failure(
        parser.load_run(runs_dir / run_id),
        parser.load_run(runs_dir / baseline_id),
        llm=llm,
        retriever=indexes[run_id],
        **kwargs,
    )
    return report, llm


# ----------------------------------------------------------------- prompts


def test_prompt_contains_ids_table_failure_and_version(runs_dir: Path, indexes) -> None:
    parsed = parser.load_run(runs_dir / "oom_run")
    base = parser.load_run(runs_dir / "good_run")
    table = stages.build_stage_table(parsed)
    failure = stages.find_first_failure(table, parsed)
    diffs = [(differ.diff_item_id(d), d) for d in differ.diff_runs(parsed, base)]
    chunks = [hit.chunk for hit in indexes["oom_run"].hybrid_search("exit code 137", k=3)]
    bundle = prompts.build_explanation_prompt(
        run_id="oom_run", baseline_run_id="good_run", pipeline=parsed.bundle.pipeline,
        stage_rows=table, failure_stage=failure.stage, failure_status=failure.status,
        failure_error=failure.error, failure_last_error_line=failure.last_error_line,
        diff_items=diffs, chunks=chunks,
    )
    assert bundle.version == prompts.PROMPT_VERSION
    text = bundle.full_text
    assert f"PROMPT_VERSION: {prompts.PROMPT_VERSION}" in text
    assert "FIRST FAILURE" in text and "stage=transform status=failed" in text
    assert "[diff:transform:metrics.mem_mb]" in text
    for chunk in chunks:
        assert f"[{chunk.chunk_id}]" in text
    assert set(bundle.allowed_citation_ids) >= {"diff:transform:metrics.mem_mb", "oom_run:transform:1-5"}
    assert "untrusted" in bundle.system.lower()
    assert "insufficient_evidence" in bundle.user


def test_prompt_middle_truncation_keeps_head_and_tail() -> None:
    from app.chunker import Chunk

    lines = [f"{i:04d} filler line for the log body" for i in range(1, 120)]
    lines[-1] = "0119 ERROR ValueError: general_names must be a non-empty list"
    chunk = Chunk(chunk_id="r:s:1-119", run_id="r", stage="s", status="failed",
                  start_line=1, end_line=119, text="\n".join(lines),
                  log_file="logs/s.log")
    bundle = prompts.build_explanation_prompt(
        run_id="r", baseline_run_id=None, pipeline="p", stage_rows=[],
        failure_stage="s", failure_status="failed", failure_error=None,
        failure_last_error_line=None, diff_items=[], chunks=[chunk],
    )
    assert "[r:s:1-119]" in bundle.user
    assert "0001 filler line" in bundle.user  # head kept
    assert "ValueError: general_names must be a non-empty list" in bundle.user  # tail kept
    assert "truncated" in bundle.user
    assert len(bundle.user) < 3500


def test_prompt_truncates_long_chunks() -> None:
    bundle = prompts.build_explanation_prompt(
        run_id="r", baseline_run_id=None, pipeline="p", stage_rows=[],
        failure_stage="s", failure_status="failed", failure_error=None,
        failure_last_error_line=None, diff_items=[], chunks=[],
    )
    assert "(no baseline diff available)" in bundle.user
    assert "(no log chunks retrieved)" in bundle.user
    assert bundle.allowed_citation_ids == ()


# ------------------------------------------------------- valid answer paths


def test_valid_answer_builds_cited_report(runs_dir: Path, indexes) -> None:
    report, llm = _explain(runs_dir, indexes, "oom_run", [_answer()])
    assert len(llm.prompts) == 1
    assert report.run_id == "oom_run" and report.baseline_run_id == "good_run"
    assert report.failure_point == "transform" and report.failure_status == "failed"
    assert report.insufficient_evidence is False
    assert report.confidence_label == "High"
    assert "out of memory" in report.suspected_cause
    assert report.generated_at is not None
    citation_map = report.citation_map()
    assert set(citation_map) == {
        "diff:transform:metrics.mem_mb",
        "oom_run:transform:1-5",
        "diff:transform:duration_s",
    }
    log_citation = citation_map["oom_run:transform:1-5"]
    assert log_citation.kind == "log" and log_citation.stage == "transform"
    assert log_citation.path == "logs/transform.log" and log_citation.line == 5
    assert "exit code 137" in log_citation.text
    diff_citation = citation_map["diff:transform:metrics.mem_mb"]
    assert diff_citation.kind == "diff" and diff_citation.stage == "transform"
    assert "2150.6" in diff_citation.text and "8012.4" in diff_citation.text
    # every LLM claim's ids resolve (deterministic rule-based ruled_out items carry no chunk id)
    for finding in report.evidence_for + report.evidence_against:
        assert finding.citation_ids
        assert all(cid in citation_map for cid in finding.citation_ids)


def test_code_decides_failure_point_and_model_output_is_json_extracted(runs_dir: Path, indexes) -> None:
    raw = "Here you go:\n```json\n" + _answer() + "\n```\nDone."
    report, _ = _explain(runs_dir, indexes, "oom_run", [raw])
    assert report.failure_point == "transform"


def test_unknown_citation_is_rejected_and_retried_with_feedback(
    runs_dir: Path, indexes, caplog: pytest.LogCaptureFixture
) -> None:
    bad = _answer(evidence_for=[{"claim": "made up", "citation_ids": ["fake:chunk:1"]}])
    with caplog.at_level(logging.WARNING, logger="inframind.agent"):
        report, llm = _explain(runs_dir, indexes, "oom_run", [bad, _answer()])
    assert len(llm.prompts) == 2
    assert "fake:chunk:1" in llm.prompts[1]  # feedback names the offending id
    assert report.insufficient_evidence is False
    assert "fake:chunk:1" not in report.citation_map()
    warn = next(r for r in caplog.records if "rejected model output" in r.getMessage())
    message = warn.getMessage()
    assert prompts.PROMPT_VERSION in message
    assert "fake:chunk:1" in message and "raw=" in message


def test_claim_without_citations_is_rejected(runs_dir: Path, indexes) -> None:
    bad = _answer(evidence_for=[{"claim": "no evidence", "citation_ids": []}])
    report, llm = _explain(runs_dir, indexes, "oom_run", [bad, _answer()])
    assert len(llm.prompts) == 2
    assert "has no citation_ids" in llm.prompts[1]


def test_wrong_failure_point_from_model_is_rejected(runs_dir: Path, indexes) -> None:
    bad = _answer(failure_point="validate")
    report, llm = _explain(runs_dir, indexes, "oom_run", [bad, _answer()])
    assert len(llm.prompts) == 2
    assert "failure_point must be 'transform'" in llm.prompts[1]
    assert report.failure_point == "transform"


def test_invalid_json_and_schema_errors_retry_then_raise(runs_dir: Path, indexes) -> None:
    with pytest.raises(ExplanationError) as excinfo:
        _explain(runs_dir, indexes, "oom_run", ["not json at all", "{}", "still bad"],
                 max_retries=2)
    err = excinfo.value
    assert err.prompt_version == prompts.PROMPT_VERSION
    assert err.raw_outputs == ["not json at all", "{}", "still bad"]
    assert "after 3 attempts" in str(err)


def test_cause_without_evidence_for_is_rejected(runs_dir: Path, indexes) -> None:
    bad = _answer(evidence_for=[])
    with pytest.raises(ExplanationError, match="at least one evidence_for"):
        _explain(runs_dir, indexes, "oom_run", [bad, bad, bad])


def test_failure_status_must_match_detected(runs_dir: Path, indexes) -> None:
    bad = _answer(failure_point="load", failure_status="failed")
    report, llm = _explain(runs_dir, indexes, "stall_run", [bad, _answer(
        failure_point="load", failure_status="stalled",
        suspected_cause="load waited on a table lock held by another session",
        evidence_for=[{"claim": "waiting for lock", "citation_ids": ["stall_run:load:1-7"]}],
        ruled_out=[],
    )])
    assert len(llm.prompts) == 2
    assert "failure_status must be 'stalled'" in llm.prompts[1]
    assert report.failure_status == "stalled"


# --------------------------------------------------------- abstention paths


def test_insufficient_evidence_answer_is_reported_without_cause(runs_dir: Path, indexes) -> None:
    abstain = json.dumps({
        "failure_point": "transform",
        "failure_status": "failed",
        "suspected_cause": None,
        "confidence": None,
        "insufficient_evidence": True,
        "evidence_for": [],
        "evidence_against": [],
        "ruled_out": [],
        "missing_data": ["transform stderr/traceback is not in the logs"],
        "next_check": "re-run transform with stderr forwarded",
    })
    report, _ = _explain(runs_dir, indexes, "missing_evidence_run", [abstain])
    assert report.insufficient_evidence is True
    assert report.suspected_cause is None and report.confidence is None
    assert report.failure_point == "transform" and report.failure_status == "failed"
    assert "traceback" in report.missing_data[0]


def test_abstain_answer_with_a_cause_is_rejected(runs_dir: Path, indexes) -> None:
    bad = json.dumps({
        "failure_point": "transform", "failure_status": "failed",
        "suspected_cause": "maybe OOM", "confidence": None,
        "insufficient_evidence": True, "evidence_for": [], "evidence_against": [],
        "ruled_out": [], "missing_data": ["x"], "next_check": None,
    })
    with pytest.raises(ExplanationError, match="suspected_cause=null"):
        _explain(runs_dir, indexes, "missing_evidence_run", [bad, bad, bad])


def test_abstention_gate_overrides_unsupported_cause(runs_dir: Path, indexes) -> None:
    invented = json.dumps({
        "failure_point": "transform", "failure_status": "failed",
        "suspected_cause": "transform failed because of a configuration problem",
        "confidence": 0.9,
        "insufficient_evidence": False,
        "evidence_for": [
            {"claim": "transform status changed", "citation_ids": ["diff:transform:status"]},
            {"claim": "log says exited 1", "citation_ids": ["missing_evidence_run:transform:1-4"]},
        ],
        "evidence_against": [], "ruled_out": [],
        "missing_data": [], "next_check": None,
    })
    report, _ = _explain(runs_dir, indexes, "missing_evidence_run", [invented])
    assert report.insufficient_evidence is True
    assert report.suspected_cause is None and report.confidence is None
    assert any("does not explain the cause" in m for m in report.missing_data)
    assert report.failure_point == "transform"


def test_gate_accepts_cause_backed_by_clue_diff(runs_dir: Path, indexes) -> None:
    answer = _answer(
        evidence_for=[{"claim": "memory spiked", "citation_ids": ["diff:transform:metrics.mem_mb"]}],
        ruled_out=[],
    )
    report, _ = _explain(runs_dir, indexes, "oom_run", [answer])
    assert report.insufficient_evidence is False
    assert "memory" in report.suspected_cause


@pytest.mark.parametrize(
    "run_id,stage,status,clue_id,extra",
    [
        ("version_run", "transform", "failed", "version_run:transform:1-3", {}),
        ("stall_run", "load", "stalled", "stall_run:load:1-7", {}),
        ("auth_run", "load", "failed", "auth_run:load:1-3", {}),
        ("schema_drift_run", "validate", "failed", "schema_drift_run:validate:1-3", {}),
        ("schema_drift_run", "validate", "failed", "diff:validate:error", {}),
    ],
)
def test_gate_accepts_real_clues_for_every_scenario(
    runs_dir: Path, indexes, run_id, stage, status, clue_id, extra
) -> None:
    answer = _answer(
        failure_point=stage, failure_status=status, evidence_for=[
            {"claim": "clue visible in cited evidence", "citation_ids": [clue_id]}
        ], ruled_out=[], **extra,
    )
    report, _ = _explain(runs_dir, indexes, run_id, [answer])
    assert report.insufficient_evidence is False
    assert report.failure_point == stage and report.failure_status == status
    assert clue_id in report.citation_map()


def test_no_evidence_at_all_abstains_without_calling_llm(runs_dir: Path) -> None:
    llm = FakeLLM([])
    report = explain_failure(parser.load_run(runs_dir / "oom_run"), None, llm=llm, retriever=None)
    assert llm.prompts == []
    assert report.insufficient_evidence is True
    assert report.suspected_cause is None
    assert report.failure_point == "transform"
    assert any("no log chunks" in m for m in report.missing_data)


def test_clean_run_needs_no_explanation(runs_dir: Path, indexes) -> None:
    llm = FakeLLM([])
    report = explain_failure(
        parser.load_run(runs_dir / "good_run"), parser.load_run(runs_dir / "good_run"),
        llm=llm, retriever=indexes["good_run"],
    )
    assert llm.prompts == []
    assert report.failure_point is None and report.insufficient_evidence is False
    assert report.citations == []


# ------------------------------------------------------------ redaction etc


def test_secrets_never_reach_prompt_or_report(runs_dir: Path, indexes) -> None:
    answer = _answer(
        failure_point="load", failure_status="failed",
        suspected_cause="load was rejected with 401 because the database password is wrong",
        evidence_for=[{
            "claim": "401 and password failure in load log; dsn config changed",
            "citation_ids": ["auth_run:load:1-3", "diff:load:config.dsn"],
        }],
        ruled_out=[],
    )
    report, llm = _explain(runs_dir, indexes, "auth_run", [answer])
    assert "hunter2" not in llm.prompts[0]
    assert "[REDACTED]" in llm.prompts[0]
    assert "hunter2" not in json.dumps(report.model_dump(mode="json"))
    assert report.insufficient_evidence is False


def test_real_run_explanation_cites_real_log_lines(runs_dir: Path, indexes) -> None:
    # the chunk holding the pytest summary is the retrieval target for this failure
    chunks = chunker.chunk_run(parser.load_run(runs_dir / "real_fail_run"))
    summary_chunk = next(
        c for c in chunks if c.stage == "Run tests" and "short test summary info" in c.text
    )
    answer = json.dumps({
        "failure_point": "Run tests", "failure_status": "failed",
        "suspected_cause": "pytest errored in test_https_warnings while issuing a cert",
        "confidence": 0.7, "insufficient_evidence": False,
        "evidence_for": [{"claim": "ValueError general_names in test summary",
                          "citation_ids": [summary_chunk.chunk_id]}],
        "evidence_against": [], "ruled_out": [], "missing_data": [],
        "next_check": "pin cryptography/trustme versions",
    })
    report, llm = _explain(runs_dir, indexes, "real_fail_run", [answer],
                           baseline_id="real_good_run")
    assert report.failure_point == "Run tests"
    assert f"[{summary_chunk.chunk_id}]" in llm.prompts[0]  # it was actually shown to the model
    citation = report.citation_map()[summary_chunk.chunk_id]
    assert citation.kind == "log" and citation.path == "logs/04_run_tests.log"
    assert "ValueError" in summary_chunk.text  # the chunk carries the cause
    assert "ValueError: general_names must be a non-empty list" in citation.text  # exact matched line
    assert citation.line == 95  # exact 1-based line holding the ValueError
    assert summary_chunk.start_line <= citation.line <= summary_chunk.end_line
    assert "diff:Run_tests:status" in llm.prompts[0]


def test_bracketed_citation_ids_are_accepted(runs_dir: Path, indexes) -> None:
    answer = _answer(
        evidence_for=[{"claim": "bracketed id copied from prompt",
                       "citation_ids": ["[oom_run:transform:1-5]", " [diff:transform:error] "]}],
        ruled_out=[],
    )
    report, llm = _explain(runs_dir, indexes, "oom_run", [answer])
    assert len(llm.prompts) == 1  # accepted without a retry
    assert "oom_run:transform:1-5" in report.citation_map()
    assert "[diff:transform:error]" not in report.citation_map()


def test_gemini_llm_parses_fake_client_response() -> None:
    captured: dict = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            captured.update(kwargs)
            return type("R", (), {"text": '{"ok": true}'})()

    llm = GeminiLLM(api_key="k", model="gemini-3.5-flash-lite",
                    client=type("C", (), {"models": FakeModels()})())
    assert llm.generate("PROMPT_VERSION: test") == '{"ok": true}'
    assert captured["model"] == "gemini-3.5-flash-lite"
    assert "PROMPT_VERSION" in captured["contents"]
    config = captured.get("config")
    assert config is not None and config.response_mime_type == "application/json"
    assert config.temperature == 0.0 and config.max_output_tokens == 2048


def test_gemini_llm_retries_transient_errors() -> None:
    attempts = {"n": 0}

    class FlakyModels:
        def generate_content(self, **kwargs):
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise ConnectionError("503 unavailable")
            return type("R", (), {"text": '{"ok": true}'})()

    llm = GeminiLLM(api_key="k", model="m", max_api_retries=3,
                    client=type("C", (), {"models": FlakyModels()})())
    assert llm.generate("x") == '{"ok": true}'
    assert attempts["n"] == 3


def test_gemini_llm_gives_up_after_retries() -> None:
    class DeadModels:
        def generate_content(self, **kwargs):
            raise ConnectionError("down")

    llm = GeminiLLM(api_key="k", model="m", max_api_retries=2,
                    client=type("C", (), {"models": DeadModels()})())
    with pytest.raises(RuntimeError, match="failed after 2 attempts"):
        llm.generate("x")


def test_gemini_llm_without_key_raises() -> None:
    llm = GeminiLLM(api_key=None)
    llm.api_key = None
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        llm.generate("hi")


def test_llm_answer_schema_rejects_bad_confidence() -> None:
    with pytest.raises(Exception):
        LLMAnswer.model_validate({
            "failure_point": "x", "failure_status": "failed", "confidence": 3.0,
        })
