from pathlib import Path

from app import config


def test_defaults_when_env_is_clear(monkeypatch):
    for name in (
        "GEMINI_MODEL",
        "GEMINI_EMBED_MODEL",
        "INFRAMIND_RUNS_DIR",
        "INFRAMIND_INDEX_DIR",
        "INFRAMIND_BASELINE",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = config.get_settings()

    assert settings.llm_model == config.DEFAULT_LLM_MODEL == "gemini-3.5-flash-lite"
    assert settings.embed_model == config.DEFAULT_EMBED_MODEL == "gemini-embedding-001"
    assert settings.runs_dir == config.PROJECT_ROOT / "runs"
    assert settings.index_dir == config.PROJECT_ROOT / "runs" / "_index"
    assert settings.baseline_run is None


def test_env_overrides(monkeypatch, tmp_path: Path):
    idx_dir = tmp_path / "idx"
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "gemini-embedding-2")
    monkeypatch.setenv("INFRAMIND_RUNS_DIR", "custom_runs")
    monkeypatch.setenv("INFRAMIND_INDEX_DIR", str(idx_dir))
    monkeypatch.setenv("INFRAMIND_BASELINE", "good")

    settings = config.get_settings()

    assert settings.llm_model == "gemini-3.5-flash"
    assert settings.embed_model == "gemini-embedding-2"
    assert settings.runs_dir == config.PROJECT_ROOT / "custom_runs"
    assert settings.index_dir == idx_dir
    assert settings.baseline_run == "good"


def test_blank_env_value_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "   ")
    assert config.get_settings().llm_model == config.DEFAULT_LLM_MODEL


def test_api_key_is_not_in_repr():
    settings = config.Settings(gemini_api_key="secret-value")
    assert "secret-value" not in repr(settings)
    assert settings.has_gemini_key is True
    assert config.Settings().has_gemini_key is False
