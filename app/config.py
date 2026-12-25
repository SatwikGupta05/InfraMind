"""Runtime configuration for InfraMind.

Every value is read from the process environment (a local ``.env`` is loaded on
import). Nothing here touches the network.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")

# Verified against the Gemini API on 2026-12-23:
# - gemini-2.5-flash is rejected (404, no longer available to new users)
# - gemini-3.5-flash-lite works and is the current Flash-Lite release
# - gemini-embedding-001 returns 3072-dim vectors
DEFAULT_LLM_MODEL = "gemini-3.5-flash-lite"
DEFAULT_EMBED_MODEL = "gemini-embedding-001"
DEFAULT_BASELINE_RUN: str | None = None


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _path(name: str, default: Path) -> Path:
    raw = _env(name)
    path = Path(raw).expanduser() if raw else default
    return path if path.is_absolute() else PROJECT_ROOT / path


@dataclass(frozen=True)
class Settings:
    """Resolved runtime settings. Construct via :func:`get_settings`."""

    gemini_api_key: str | None = field(default=None, repr=False)
    llm_model: str = DEFAULT_LLM_MODEL
    embed_model: str = DEFAULT_EMBED_MODEL
    runs_dir: Path = PROJECT_ROOT / "runs"
    index_dir: Path = PROJECT_ROOT / "runs" / "_index"
    baseline_run: str | None = DEFAULT_BASELINE_RUN

    @property
    def has_gemini_key(self) -> bool:
        return bool(self.gemini_api_key)


def get_settings() -> Settings:
    """Read settings from the current environment (re-read on every call)."""
    runs_dir = _path("INFRAMIND_RUNS_DIR", PROJECT_ROOT / "runs")
    index_dir = _path("INFRAMIND_INDEX_DIR", runs_dir / "_index")
    return Settings(
        gemini_api_key=_env("GEMINI_API_KEY"),
        llm_model=_env("GEMINI_MODEL", DEFAULT_LLM_MODEL),
        embed_model=_env("GEMINI_EMBED_MODEL", DEFAULT_EMBED_MODEL),
        runs_dir=runs_dir,
        index_dir=index_dir,
        baseline_run=_env("INFRAMIND_BASELINE", DEFAULT_BASELINE_RUN),
    )
