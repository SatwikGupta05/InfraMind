"""Offline tests for the InfraMind FastAPI backend (app/api.py)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.embed import HashingEmbedder
from lab import gen_runs


class _StubLLM:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def generate(self, prompt: str) -> str:
        return json.dumps(self.payload)


def _copy_run(src_root: Path, dst_root: Path, run_id: str) -> Path:
    src = src_root / run_id
    dst = dst_root / run_id
    shutil.copytree(src, dst)
    return dst


@pytest.fixture(scope="module")
def generated_runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("api_runs")
    gen_runs.generate_all(target)
    return target


def _write_minimal_run(
    base_dir: Path,
    run_id: str,
    *,
    stage_status: str = "failed",
    config: dict | None = None,
    log_text: str | None = None,
) -> Path:
    run_dir = base_dir / run_id
    logs_dir = run_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    bundle = {
        "run_id": run_id,
        "pipeline": "demo-etl",
        "created_at": "2026-12-20T10:00:00Z",
        "config": config or {},
        "stages": [
            {
                "name": "ingest",
                "deps": [],
                "status": "success",
                "duration_s": 5.0,
                "tool_version": "1.0.0",
                "error": None,
                "config": {},
            },
            {
                "name": "transform",
                "deps": ["ingest"],
                "status": stage_status,
                "duration_s": 12.0,
                "tool_version": "1.0.0",
                "error": "boom" if stage_status == "failed" else None,
                "config": {},
            },
        ],
    }
    (run_dir / "run.json").write_text(json.dumps(bundle), encoding="utf-8")
    (run_dir / "metrics.csv").write_text(
        "stage,cpu_pct,mem_mb,rows\ningest,25.0,120.0,1000\ntransform,80.0,512.0,1000\n",
        encoding="utf-8",
    )
    if log_text is not None:
        (logs_dir / "transform.log").write_text(log_text, encoding="utf-8")
    return run_dir


def test_health_reports_settings(tmp_path: Path) -> None:
    app = create_app(runs_dir=tmp_path, has_gemini_key=False)
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["has_gemini_key"] is False
    assert "llm_model" in data
    assert "embed_model" in data
    assert "default_baseline" in data


def test_list_runs_returns_demo_runs_and_excludes_internal_dirs(
    tmp_path: Path, generated_runs_dir: Path
) -> None:
    _copy_run(generated_runs_dir, tmp_path, "good_run")
    _copy_run(generated_runs_dir, tmp_path, "oom_run")
    (tmp_path / "_index").mkdir()
    (tmp_path / "_uploads").mkdir()

    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.get("/api/runs")
    assert resp.status_code == 200
    runs = resp.json()["runs"]
    ids = {r["run_id"] for r in runs}
    assert ids == {"good_run", "oom_run"}
    oom = next(r for r in runs if r["run_id"] == "oom_run")
    assert oom["failure_point"] == "transform"
    assert oom["failure_status"] == "failed"
    assert oom["source"] == "demo"


def test_get_run_detail_includes_diffs_and_redacts_secrets(tmp_path: Path) -> None:
    secret_url = "postgresql://etl:superSecretPass99@db.internal:5432/prod"
    secret_bearer = "Bearer sk-1234567890abcdefghijklmnop"
    _write_minimal_run(
        tmp_path,
        "base_run",
        stage_status="success",
        config={"db_url": "postgresql://etl:oldpass@db.internal:5432/prod"},
        log_text="2026-12-20T10:00:01Z INFO ok\n",
    )
    _write_minimal_run(
        tmp_path,
        "secret_run",
        stage_status="failed",
        config={"db_url": secret_url, "api_token": "ghp_123456789012345678901234"},
        log_text=f"2026-12-20T10:00:01Z ERROR Authorization: {secret_bearer}\n",
    )

    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.get("/api/runs/secret_run?baseline=base_run")
    assert resp.status_code == 200
    raw = resp.text
    assert "superSecretPass99" not in raw
    assert "sk-1234567890abcdefghijklmnop" not in raw
    assert "ghp_123456789012345678901234" not in raw
    assert "[REDACTED]" in raw

    data = resp.json()
    assert data["first_failure"]["stage"] == "transform"
    assert len(data["diffs"]) > 0
    assert any(d["id"].startswith("diff:") for d in data["diffs"])


def test_get_stage_logs_filters_and_redacts(tmp_path: Path) -> None:
    _write_minimal_run(
        tmp_path,
        "log_run",
        stage_status="failed",
        log_text=(
            "2026-12-20T10:00:01Z INFO starting transform\n"
            "2026-12-20T10:00:02Z WARN retrying with token=abc123secretvalue\n"
            "2026-12-20T10:00:03Z ERROR MemoryError: unable to allocate\n"
        ),
    )

    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.get("/api/runs/log_run/logs/transform?start=2&end=3")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_lines"] == 3
    assert [line["line_no"] for line in data["lines"]] == [2, 3]
    assert "abc123secretvalue" not in resp.text
    assert "[REDACTED]" in resp.text

    filtered = client.get("/api/runs/log_run/logs/transform?q=MemoryError").json()
    assert len(filtered["lines"]) == 1
    assert filtered["lines"][0]["line_no"] == 3

    missing = client.get("/api/runs/log_run/logs/ingest")
    assert missing.status_code == 200
    assert missing.json()["lines"] == []


def test_analyze_returns_grounded_report_and_abstain(
    tmp_path: Path, generated_runs_dir: Path
) -> None:
    _copy_run(generated_runs_dir, tmp_path, "good_run")
    _copy_run(generated_runs_dir, tmp_path, "oom_run")
    _copy_run(generated_runs_dir, tmp_path, "missing_evidence_run")

    def llm_for_oom():
        return _StubLLM(
            {
                "failure_point": "transform",
                "failure_status": "failed",
                "suspected_cause": "transform ran out of memory (exit code 137)",
                "confidence": 0.95,
                "insufficient_evidence": False,
                "evidence_for": [
                    {
                        "claim": "Memory spiked well above baseline.",
                        "citation_ids": ["diff:transform:metrics.mem_mb"],
                    }
                ],
                "evidence_against": [],
                "ruled_out": [],
                "missing_data": [],
                "next_check": "Reduce batch size in transform.",
            }
        )

    client = TestClient(
        create_app(
            runs_dir=tmp_path,
            llm_factory=llm_for_oom,
            embedder_factory=lambda: HashingEmbedder(16),
            has_gemini_key=True,
        )
    )
    resp = client.post(
        "/api/analyze",
        json={"run_id": "oom_run", "baseline_id": "good_run", "mode": "bm25_only"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["report"]["failure_point"] == "transform"
    assert body["report"]["insufficient_evidence"] is False
    assert body["report"]["confidence_label"] == "Medium"
    assert body["mode"] == "bm25_only"

    # Abstention gate forces insufficient_evidence when cited diff is non-cause
    def llm_guessing():
        return _StubLLM(
            {
                "failure_point": "transform",
                "failure_status": "failed",
                "suspected_cause": "probably network blip",
                "confidence": 0.7,
                "insufficient_evidence": False,
                "evidence_for": [
                    {"claim": "Stage failed.", "citation_ids": ["diff:transform:status"]}
                ],
                "evidence_against": [],
                "ruled_out": [],
                "missing_data": [],
                "next_check": "Check stderr.",
            }
        )

    abstain_client = TestClient(
        create_app(
            runs_dir=tmp_path,
            llm_factory=llm_guessing,
            embedder_factory=lambda: HashingEmbedder(16),
            has_gemini_key=True,
        )
    )
    resp2 = abstain_client.post(
        "/api/analyze",
        json={
            "run_id": "missing_evidence_run",
            "baseline_id": "good_run",
            "mode": "bm25_only",
            "abstention_gate": True,
        },
    )
    assert resp2.status_code == 200
    assert resp2.json()["report"]["insufficient_evidence"] is True
    assert resp2.json()["report"]["suspected_cause"] is None


def test_analyze_missing_api_key_returns_400(
    tmp_path: Path, generated_runs_dir: Path
) -> None:
    _copy_run(generated_runs_dir, tmp_path, "good_run")
    _copy_run(generated_runs_dir, tmp_path, "oom_run")

    client = TestClient(create_app(runs_dir=tmp_path, has_gemini_key=False))
    resp = client.post(
        "/api/analyze",
        json={"run_id": "oom_run", "baseline_id": "good_run", "mode": "bm25_only"},
    )
    assert resp.status_code == 400
    assert "GEMINI_API_KEY" in resp.json()["detail"]


def test_export_report_markdown_json_html(tmp_path: Path) -> None:
    client = TestClient(create_app(runs_dir=tmp_path))
    report = {
        "run_id": "oom_run",
        "baseline_run_id": "good_run",
        "failure_point": "transform",
        "failure_status": "failed",
        "suspected_cause": "OOM kill",
        "confidence": 0.9,
        "insufficient_evidence": False,
        "evidence_for": [],
        "evidence_against": [],
        "ruled_out": [],
        "missing_data": [],
        "next_check": "Check memory limit.",
        "citations": [],
    }
    for fmt, expected_token, expected_ct in (
        ("markdown", "# InfraMind report — oom_run", "text/markdown"),
        ("json", '"run_id": "oom_run"', "application/json"),
        ("html", "<!doctype html>", "text/html"),
    ):
        resp = client.post("/api/report/export", json={"report": report, "format": fmt})
        assert resp.status_code == 200
        assert expected_ct in resp.headers["content-type"]
        assert "attachment" in resp.headers["content-disposition"]
        assert expected_token in resp.text


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_upload_valid_zip_bundle_appears_in_runs_and_loads(tmp_path: Path) -> None:
    bundle = {
        "run_id": "custom_zip_run",
        "pipeline": "custom-etl",
        "stages": [
            {"name": "extract", "deps": [], "status": "success", "duration_s": 2.0},
            {"name": "load", "deps": ["extract"], "status": "failed", "error": "timeout"},
        ],
    }
    zip_bytes = _make_zip_bytes(
        {
            "custom_zip_run/run.json": json.dumps(bundle).encode("utf-8"),
            "custom_zip_run/logs/load.log": b"2026-12-20T10:00:00Z ERROR timed out\n",
        }
    )

    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("custom_zip_run.zip", zip_bytes, "application/zip"))],
    )
    assert resp.status_code == 201
    created = resp.json()["run"]
    assert created["run_id"] == "custom_zip_run"
    assert created["source"] == "upload"
    assert created["failure_point"] == "load"

    runs = client.get("/api/runs").json()["runs"]
    assert any(r["run_id"] == "custom_zip_run" and r["source"] == "upload" for r in runs)
    detail = client.get("/api/runs/custom_zip_run")
    assert detail.status_code == 200
    assert detail.json()["source"] == "upload"


def test_upload_valid_multifile_bundle(tmp_path: Path) -> None:
    bundle = {
        "run_id": "multi_run",
        "pipeline": "multi-pipe",
        "stages": [{"name": "step", "deps": [], "status": "failed", "error": "fail"}],
    }
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[
            ("files", ("run.json", json.dumps(bundle).encode("utf-8"), "application/json")),
            ("files", ("metrics.csv", b"stage,cpu_pct,mem_mb,rows\nstep,10,50,5\n", "text/csv")),
            ("files", ("step.log", b"2026-12-20T10:00:00Z ERROR ValueError: bad row\n", "text/plain")),
        ],
    )
    assert resp.status_code == 201
    assert resp.json()["run"]["has_metrics"] is True
    assert resp.json()["run"]["has_logs"] is True


def test_upload_rejects_zip_slip_path_traversal(tmp_path: Path) -> None:
    zip_bytes = _make_zip_bytes(
        {
            "../escape.txt": b"nope",
            "run.json": json.dumps(
                {"run_id": "bad", "stages": [{"name": "a", "deps": [], "status": "success"}]}
            ).encode("utf-8"),
        }
    )
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("evil.zip", zip_bytes, "application/zip"))],
    )
    assert resp.status_code == 400
    assert not (tmp_path / "escape.txt").exists()


def test_upload_rejects_invalid_run_json(tmp_path: Path) -> None:
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("run.json", b'{"run_id": "missing_stages"}', "application/json"))],
    )
    assert resp.status_code == 400
    assert "stages" in resp.json()["detail"].lower()


def test_upload_rejects_oversized_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api as api_mod

    monkeypatch.setattr(api_mod, "MAX_UPLOAD_BYTES", 50)
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("run.json", b"x" * 100, "application/json"))],
    )
    assert resp.status_code == 413


def test_delete_upload_only_deletes_uploaded_runs(tmp_path: Path) -> None:
    _write_minimal_run(tmp_path, "demo_run", stage_status="success")
    bundle = {
        "run_id": "temp_upload",
        "stages": [{"name": "s1", "deps": [], "status": "success"}],
    }
    client = TestClient(create_app(runs_dir=tmp_path))
    assert client.delete("/api/uploads/demo_run").status_code == 404
    assert (tmp_path / "demo_run").is_dir()

    up = client.post(
        "/api/uploads",
        files=[("files", ("run.json", json.dumps(bundle).encode("utf-8"), "application/json"))],
    )
    assert up.status_code == 201
    deleted = client.delete("/api/uploads/temp_upload")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == "temp_upload"
    assert not (tmp_path / "_uploads" / "temp_upload").exists()


def test_upload_nested_run_json_is_found_and_strictly_validated(tmp_path: Path) -> None:
    bundle = {
        "run_id": "deep_nested_run",
        "pipeline": "nested-pipe",
        "stages": [
            {"name": "build", "deps": [], "status": "success"},
            {"name": "test", "deps": ["build"], "status": "failed", "error": "assertion failed"},
        ],
    }
    zip_bytes = _make_zip_bytes(
        {
            "export/2026/deep_nested_run/run.json": json.dumps(bundle).encode("utf-8"),
            "export/2026/deep_nested_run/logs/test.log": b"2026-12-20T10:00:00Z ERROR assertion failed\n",
        }
    )
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("nested.zip", zip_bytes, "application/zip"))],
    )
    assert resp.status_code == 201
    created = resp.json()["run"]
    assert created["run_id"] == "deep_nested_run"
    assert created["failure_point"] == "test"


def test_upload_raw_logs_zip_without_run_json_synthesizes_bundle(tmp_path: Path) -> None:
    zip_bytes = _make_zip_bytes(
        {
            "my_logs/01_setup.log": b"2026-12-20T10:00:00Z INFO setup complete\n",
            "my_logs/02_train.log": (
                b"2026-12-20T10:01:00Z INFO starting training\n"
                b"2026-12-20T10:01:05Z ERROR MemoryError: out of memory (exit code 137)\n"
            ),
            "my_logs/03_deploy.log": b"2026-12-20T10:02:00Z INFO waiting\n",
            "__MACOSX/._01_setup.log": b"junk",
        }
    )
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("ci_logs.zip", zip_bytes, "application/zip"))],
    )
    assert resp.status_code == 201
    created = resp.json()["run"]
    assert created["source"] == "upload"
    assert created["stage_count"] == 3
    assert created["failure_point"] == "02_train"
    assert created["failure_status"] == "failed"

    detail = client.get(f"/api/runs/{created['run_id']}").json()
    assert detail["stages"][0]["status"] == "success"
    assert detail["stages"][1]["status"] == "failed"
    assert detail["stages"][2]["effective_status"] == "skipped"


def test_upload_raw_logs_with_no_errors_marks_clean(tmp_path: Path) -> None:
    zip_bytes = _make_zip_bytes(
        {
            "clean.log": b"2026-12-20T10:00:00Z INFO all checks passed\n",
        }
    )
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("clean_logs.zip", zip_bytes, "application/zip"))],
    )
    assert resp.status_code == 201
    created = resp.json()["run"]
    assert created["failure_point"] is None


def test_upload_zip_with_neither_run_json_nor_logs_returns_400(tmp_path: Path) -> None:
    zip_bytes = _make_zip_bytes({"README.md": b"nothing useful here\n"})
    client = TestClient(create_app(runs_dir=tmp_path))
    resp = client.post(
        "/api/uploads",
        files=[("files", ("empty.zip", zip_bytes, "application/zip"))],
    )
    assert resp.status_code == 400
    assert "run.json" in resp.json()["detail"].lower()


def test_chat_returns_grounded_answer_with_resolved_citations(
    tmp_path: Path, generated_runs_dir: Path
) -> None:
    _copy_run(generated_runs_dir, tmp_path, "good_run")
    _copy_run(generated_runs_dir, tmp_path, "oom_run")

    def llm():
        return _StubLLM(
            {
                "answer": "transform hit exit code 137 after memory spiked (token=ghp_123456789012345678901234).",
                "citation_ids": ["oom_run:transform:1-5", "diff:transform:metrics.mem_mb"],
                "insufficient_evidence": False,
            }
        )

    client = TestClient(
        create_app(
            runs_dir=tmp_path,
            llm_factory=llm,
            embedder_factory=lambda: HashingEmbedder(16),
            has_gemini_key=True,
        )
    )
    resp = client.post(
        "/api/chat",
        json={
            "run_id": "oom_run",
            "baseline_id": "good_run",
            "message": "Why did transform exit 137?",
            "history": [],
            "mode": "bm25_only",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert "ghp_123456789012345678901234" not in body["answer"]
    assert "[REDACTED]" in body["answer"]
    assert body["citation_ids"] == ["oom_run:transform:1-5", "diff:transform:metrics.mem_mb"]
    log_cite = next(c for c in body["citations"] if c["kind"] == "log")
    assert log_cite["line"] == 5
    assert body["retrieved_chunks"] >= 1


def test_chat_filters_out_unknown_citation_ids(
    tmp_path: Path, generated_runs_dir: Path
) -> None:
    _copy_run(generated_runs_dir, tmp_path, "oom_run")

    def llm():
        return _StubLLM(
            {
                "answer": "Checked the logs.",
                "citation_ids": ["oom_run:transform:1-5", "hallucinated:id:999"],
                "insufficient_evidence": False,
            }
        )

    client = TestClient(
        create_app(runs_dir=tmp_path, llm_factory=llm, has_gemini_key=True)
    )
    resp = client.post(
        "/api/chat",
        json={"run_id": "oom_run", "message": "exit 137", "mode": "bm25_only"},
    )
    assert resp.status_code == 200
    assert resp.json()["citation_ids"] == ["oom_run:transform:1-5"]


def test_chat_honest_refusal_when_insufficient_evidence(
    tmp_path: Path, generated_runs_dir: Path
) -> None:
    _copy_run(generated_runs_dir, tmp_path, "missing_evidence_run")

    def llm():
        return _StubLLM(
            {
                "answer": "The logs do not record stderr or a traceback explaining exit status 1.",
                "citation_ids": [],
                "insufficient_evidence": True,
            }
        )

    client = TestClient(
        create_app(runs_dir=tmp_path, llm_factory=llm, has_gemini_key=True)
    )
    resp = client.post(
        "/api/chat",
        json={"run_id": "missing_evidence_run", "message": "What caused this?", "mode": "bm25_only"},
    )
    assert resp.status_code == 200
    assert resp.json()["insufficient_evidence"] is True
    assert resp.json()["citation_ids"] == []


def test_chat_missing_api_key_returns_400(tmp_path: Path, generated_runs_dir: Path) -> None:
    _copy_run(generated_runs_dir, tmp_path, "oom_run")
    client = TestClient(create_app(runs_dir=tmp_path, has_gemini_key=False))
    resp = client.post(
        "/api/chat",
        json={"run_id": "oom_run", "message": "Why did it fail?", "mode": "bm25_only"},
    )
    assert resp.status_code == 400
    assert "GEMINI_API_KEY" in resp.json()["detail"]


def test_chat_advice_question_returns_recommendation_and_unconfirmed_without_refusal(
    tmp_path: Path, generated_runs_dir: Path
) -> None:
    _copy_run(generated_runs_dir, tmp_path, "schema_drift_run")

    def llm():
        return _StubLLM(
            {
                "answer": None,
                "recommendation": "Add a schema compatibility check before load and rotate token=ghp_123456789012345678901234.",
                "unconfirmed": "The exact mapping file is not in the logs; check the repository's ingestion code.",
                "citation_ids": [],
                "insufficient_evidence": False,
            }
        )

    client = TestClient(
        create_app(runs_dir=tmp_path, llm_factory=llm, has_gemini_key=True)
    )
    resp = client.post(
        "/api/chat",
        json={
            "run_id": "schema_drift_run",
            "message": "How should we fix this and prevent it from recurring?",
            "mode": "bm25_only",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert body["answer"] is None
    assert "schema compatibility check" in body["recommendation"]
    assert "ghp_123456789012345678901234" not in body["recommendation"]
    assert "[REDACTED]" in body["recommendation"]
    assert "repository's ingestion code" in body["unconfirmed"]
    assert body["citation_ids"] == []
