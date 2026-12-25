"""Data models for InfraMind run bundles and reports.

A run bundle on disk is ``run.json`` plus ``metrics.csv`` plus ``logs/<stage>.log``.
``RunBundle`` models ``run.json``; ``MetricRow`` models one row of ``metrics.csv``.
``DiffItem``, ``Citation``, ``Finding`` and ``Report`` model the analysis output.

The models are deliberately permissive about extra fields (``extra="allow"``) so a
bundle can gain fields without breaking older code, and strict about the fields
the v1 pipeline relies on.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

StageStatus = Literal["success", "failed", "stalled", "skipped"]
TerminalStatus = Literal["failed", "stalled"]
CitationKind = Literal["log", "metric", "diff"]
Severity = Literal["info", "warning", "critical"]
ConfidenceLabel = Literal["High", "Medium", "Low / insufficient"]
RuleStatus = Literal["fired", "not_fired", "not_checkable"]


class Stage(BaseModel):
    """One stage of a pipeline run (an entry in ``run.json``)."""

    model_config = ConfigDict(extra="allow")

    name: str = Field(min_length=1)
    deps: list[str] = Field(default_factory=list)
    status: StageStatus
    start: datetime | None = None
    duration_s: float | None = Field(default=None, ge=0)
    tool_version: str | None = None
    error: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("status", mode="before")
    @classmethod
    def _normalize_status(cls, value: Any) -> Any:
        if isinstance(value, str) and value.strip().lower() == "not_run":
            return "skipped"
        return value


class RunBundle(BaseModel):
    """Contents of ``run.json`` for a single run."""

    model_config = ConfigDict(extra="allow")

    run_id: str = Field(min_length=1)
    # Ground truth used only by tests and evals; never passed to the LLM.
    fault_label: str | None = None
    pipeline: str | None = None
    created_at: datetime | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    stages: list[Stage] = Field(min_length=1)

    @field_validator("stages")
    @classmethod
    def _stage_names_unique(cls, stages: list[Stage]) -> list[Stage]:
        seen: set[str] = set()
        dupes: list[str] = []
        for stage in stages:
            if stage.name in seen and stage.name not in dupes:
                dupes.append(stage.name)
            seen.add(stage.name)
        if dupes:
            raise ValueError(f"duplicate stage names: {dupes}")
        return stages

    @model_validator(mode="after")
    def _deps_reference_known_stages(self) -> "RunBundle":
        known = {stage.name for stage in self.stages}
        for stage in self.stages:
            missing = [dep for dep in stage.deps if dep not in known]
            if missing:
                raise ValueError(
                    f"stage '{stage.name}' depends on unknown stage(s): {missing}"
                )
        return self

    def get_stage(self, name: str) -> Stage | None:
        """Return the stage with this name, or ``None``."""
        for stage in self.stages:
            if stage.name == name:
                return stage
        return None

    def stage_names(self) -> list[str]:
        return [stage.name for stage in self.stages]


class MetricRow(BaseModel):
    """One row of ``metrics.csv`` (per stage)."""

    model_config = ConfigDict(extra="allow")

    stage: str = Field(min_length=1)
    cpu_pct: float | None = Field(default=None, ge=0)
    mem_mb: float | None = Field(default=None, ge=0)
    rows: int | None = Field(default=None, ge=0)


class DiffItem(BaseModel):
    """One difference between the failing run and the baseline run."""

    stage: str = Field(min_length=1)
    field: str = Field(min_length=1)
    baseline: Any = None
    current: Any = None
    severity: Severity = "info"
    note: str | None = None


class Citation(BaseModel):
    """A pointer to something the user can check: a log line, metric row, or diff."""

    id: str = Field(min_length=1)
    kind: CitationKind
    stage: str = Field(min_length=1)
    path: str | None = None
    line: int | None = Field(default=None, ge=1)
    text: str | None = None


class Finding(BaseModel):
    """A claim together with the ids of the citations that support it."""

    claim: str = Field(min_length=1)
    citation_ids: list[str] = Field(default_factory=list)


class Report(BaseModel):
    """Fixed output of the InfraMind analysis."""

    run_id: str = Field(min_length=1)
    run_started_at: str | None = None
    baseline_run_id: str | None = None
    baseline_checked: list[str] = Field(default_factory=list)
    is_baseline_run: bool = False
    explanation_source: Literal["deterministic", "llm"] = "llm"
    failure_point: str | None = None
    failure_status: TerminalStatus | None = None
    suspected_cause: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence_label: ConfidenceLabel | None = None
    insufficient_evidence: bool = False
    diff_items: list[DiffItem] = Field(default_factory=list)
    diff_checked: list[str] = Field(default_factory=list)
    evidence_for: list[Finding] = Field(default_factory=list)
    evidence_against: list[Finding] = Field(default_factory=list)
    ruled_out: list[Finding] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    next_check: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    generated_at: datetime | None = None

    def citation_map(self) -> dict[str, Citation]:
        """Citations keyed by id, for resolving ``Finding.citation_ids``."""
        return {citation.id: citation for citation in self.citations}
