"""Cited explanation step: Gemini explains, deterministic code decides.

Flow (``explain_failure``):
1. Deterministic backbone: stage table + first failure (``app.stages``) and the
   redacted diff against the baseline (``app.differ`` + ``app.redact``).
2. Retrieve redacted log chunks for the failing stage with the hybrid index
   (``app.retrieve``); build a versioned prompt (``app.prompts``).
3. Pre-gate: no diff items and no chunks -> abstain without calling the model.
4. Call the LLM, parse its JSON answer, and validate it strictly:
   - failure_point / failure_status must equal the detected ones
   - every claim needs >= 1 citation id and every id must be one of the ids that
     were actually shown to the model
   - a non-abstaining answer needs a cause, a confidence, and evidence_for
   - an abstaining answer must not name a cause
   Invalid answers are retried with the validation errors appended as feedback;
   each failed attempt logs the raw model output with the prompt version. After
   ``max_retries`` failures ``ExplanationError`` is raised.
5. Abstention gate on the accepted answer: a claimed cause must rest on at least
   one cause-grade citation (a clue-level diff such as tool_version / config /
   memory / duration, or a log chunk containing a concrete error signal). If it
   does not, the report is forced to ``insufficient_evidence`` with no cause.
6. Citations are resolved from the shown evidence only (diff items and chunks),
   so the report never points at anything the model was not given.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app import differ, prompts, stages
from app.chunker import Chunk
from app.models import Citation, DiffItem, Finding, Report
from app.parser import ParsedRun
from app.redact import redact_diff_items, redact_text
from app.retrieve import HybridIndex

LOGGER = logging.getLogger("inframind.agent")

CLUE_DIFF_FIELDS = ("tool_version", "duration_s", "metrics.mem_mb", "metrics.cpu_pct")
CLUE_DIFF_PREFIXES = ("config.",)
CLUE_PATTERN = re.compile(
    r"(memoryerror|out of memory|oom|exit code 137|killed|waiting for lock|lock wait|"
    r"lock on table|\b401\b|unauthorized|password authentication|mismatch|"
    r"missing columns|valueerror|typeerror|traceback \(most recent call last\)|"
    r"timeout|timed out|permission denied|connection refused)",
    re.IGNORECASE,
)
# diff fields that describe the failure but never explain a cause
NON_CAUSE_FIELDS = {"status", "error", "metrics.rows", "log_lines", "log_errors", "log_warnings"}


class LLM(Protocol):
    def generate(self, prompt: str) -> str: ...


class GeminiLLM:
    """Gemini text generation via google-genai (client created lazily)."""

    def __init__(self, api_key: str | None = None, model: str | None = None,
                 client: Any | None = None) -> None:
        from app.config import get_settings

        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.llm_model
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            if not self.api_key:
                raise RuntimeError("GEMINI_API_KEY is not set; cannot call Gemini")
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def generate(self, prompt: str) -> str:
        response = self.client.models.generate_content(model=self.model, contents=prompt)
        text = getattr(response, "text", None)
        if text is None:
            raise RuntimeError("Gemini returned no text")
        return text


class AnswerFinding(BaseModel):
    model_config = ConfigDict(extra="allow")

    claim: str = Field(min_length=1)
    citation_ids: list[str] = Field(default_factory=list)


class LLMAnswer(BaseModel):
    """The JSON contract the model must satisfy."""

    model_config = ConfigDict(extra="allow")

    failure_point: str
    failure_status: str
    suspected_cause: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    insufficient_evidence: bool = False
    evidence_for: list[AnswerFinding] = Field(default_factory=list)
    evidence_against: list[AnswerFinding] = Field(default_factory=list)
    ruled_out: list[AnswerFinding] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    next_check: str | None = None


class ExplanationError(RuntimeError):
    """The model failed validation after all retries."""

    def __init__(self, message: str, *, raw_outputs: Sequence[str] | None = None,
                 prompt_version: str = prompts.PROMPT_VERSION) -> None:
        super().__init__(message)
        self.raw_outputs = list(raw_outputs or [])
        self.prompt_version = prompt_version


@dataclass
class EvidencePool:
    """Everything the model was shown, so citations resolve to shown items only."""

    diffs: dict[str, DiffItem] = field(default_factory=dict)
    chunks: dict[str, Chunk] = field(default_factory=dict)

    @property
    def allowed_ids(self) -> set[str]:
        return set(self.diffs) | set(self.chunks)

    def citation_for(self, citation_id: str) -> Citation:  # pragma: no cover - guarded
        if citation_id in self.chunks:
            chunk = self.chunks[citation_id]
            text = chunk.text if len(chunk.text) <= 400 else chunk.text[:380].rstrip() + " …"
            return Citation(
                id=citation_id,
                kind="log",
                stage=chunk.stage,
                path=chunk.log_file,
                line=chunk.start_line,
                text=text,
            )
        item = self.diffs[citation_id]
        return Citation(
            id=citation_id,
            kind="diff",
            stage=item.stage,
            path=None,
            line=None,
            text=f"{item.field}: {item.baseline!r} -> {item.current!r} ({item.severity})",
        )

    def is_cause_grade(self, citation_id: str) -> bool:
        """True when this citation can explain a cause (not just restate the failure).

        - a log chunk is cause-grade when its text contains a concrete error signal
        - a diff item is cause-grade when it is a warning/critical clue field
          (tool_version, config.*, memory, cpu, duration) or an error string that
          itself carries a concrete signal (e.g. "missing columns ['price']")
        """
        if citation_id in self.chunks:
            return bool(CLUE_PATTERN.search(self.chunks[citation_id].text))
        item = self.diffs.get(citation_id)
        if item is None or item.severity == "info":
            return False
        if item.field == "error":
            return bool(CLUE_PATTERN.search(str(item.current or "")))
        if item.field in NON_CAUSE_FIELDS:
            return False
        return item.field in CLUE_DIFF_FIELDS or item.field.startswith(CLUE_DIFF_PREFIXES)


def _strip_json(text: str) -> str:
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.DOTALL)
    if fence:
        stripped = fence.group(1).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def _parse_answer(raw: str) -> LLMAnswer:
    try:
        data = json.loads(_strip_json(raw))
    except json.JSONDecodeError as exc:
        raise ValueError(f"answer is not valid JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError("answer must be a JSON object")
    try:
        return LLMAnswer.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"answer does not match schema: {exc.errors()[0]['msg']}") from exc


def validate_answer(answer: LLMAnswer, *, failure_stage: str, failure_status: str,
                    pool: EvidencePool) -> list[str]:
    """Return a list of problems (empty = valid)."""
    problems: list[str] = []
    if answer.failure_point != failure_stage:
        problems.append(
            f"failure_point must be '{failure_stage}' (determined by code), got "
            f"'{answer.failure_point}'"
        )
    if answer.failure_status != failure_status:
        problems.append(f"failure_status must be '{failure_status}', got '{answer.failure_status}'")

    allowed = pool.allowed_ids
    for bucket_name in ("evidence_for", "evidence_against", "ruled_out"):
        for finding in getattr(answer, bucket_name):
            if not finding.citation_ids:
                problems.append(f"{bucket_name} claim '{finding.claim[:60]}' has no citation_ids")
                continue
            for cid in finding.citation_ids:
                if cid not in allowed:
                    problems.append(
                        f"{bucket_name} cites unknown id '{cid}' (not in the shown evidence)"
                    )

    if answer.insufficient_evidence:
        if answer.suspected_cause is not None:
            problems.append("insufficient_evidence=true requires suspected_cause=null")
        if answer.confidence is not None:
            problems.append("insufficient_evidence=true requires confidence=null")
        if not answer.missing_data:
            problems.append("insufficient_evidence=true requires missing_data")
    else:
        if not answer.suspected_cause:
            problems.append("insufficient_evidence=false requires a suspected_cause")
        if answer.confidence is None:
            problems.append("insufficient_evidence=false requires a confidence value")
        if not answer.evidence_for:
            problems.append("insufficient_evidence=false requires at least one evidence_for claim")
    return problems


def _finding_citation_ids(findings: Sequence[AnswerFinding]) -> set[str]:
    ids: set[str] = set()
    for finding in findings:
        ids.update(finding.citation_ids)
    return ids


def _to_findings(findings: Sequence[AnswerFinding]) -> list[Finding]:
    return [Finding(claim=f.claim, citation_ids=list(f.citation_ids)) for f in findings]


def _abstain_report(
    *,
    run: ParsedRun,
    baseline_run_id: str | None,
    failure: stages.FirstFailure | None,
    missing_data: list[str],
    pool: EvidencePool | None = None,
    evidence_for: Sequence[Finding] = (),
    evidence_against: Sequence[Finding] = (),
    ruled_out: Sequence[Finding] = (),
    next_check: str | None = None,
) -> Report:
    citations: list[Citation] = []
    if pool is not None:
        cited_ids: set[str] = set()
        for finding in list(evidence_for) + list(evidence_against) + list(ruled_out):
            cited_ids.update(finding.citation_ids)
        citations = [pool.citation_for(cid) for cid in sorted(cited_ids) if cid in pool.allowed_ids]
    return Report(
        run_id=run.run_id,
        baseline_run_id=baseline_run_id,
        failure_point=failure.stage if failure else None,
        failure_status=failure.status if failure else None,  # type: ignore[arg-type]
        suspected_cause=None,
        confidence=None,
        insufficient_evidence=True,
        evidence_for=list(evidence_for),
        evidence_against=list(evidence_against),
        ruled_out=list(ruled_out),
        missing_data=missing_data,
        next_check=next_check,
        citations=citations,
        generated_at=datetime.now(timezone.utc),
    )


def explain_failure(
    run: ParsedRun,
    baseline: ParsedRun | None,
    *,
    llm: LLM,
    retriever: HybridIndex | None = None,
    embedder: Any | None = None,
    k: int = 6,
    max_retries: int = 2,
) -> Report:
    """Produce a cited Report for ``run`` (compared with ``baseline`` when given)."""
    table = stages.build_stage_table(run)
    failure = stages.find_first_failure(table, run)
    baseline_run_id = baseline.run_id if baseline is not None else None

    if failure is None:
        return Report(
            run_id=run.run_id,
            baseline_run_id=baseline_run_id,
            failure_point=None,
            failure_status=None,
            suspected_cause=None,
            confidence=None,
            insufficient_evidence=False,
            missing_data=[],
            next_check="none: all stages succeeded",
            citations=[],
            generated_at=datetime.now(timezone.utc),
        )

    diff_items: list[DiffItem] = []
    if baseline is not None:
        diff_items = redact_diff_items(differ.diff_runs(run, baseline))
    diff_pairs = [(differ.diff_item_id(item), item) for item in diff_items]

    chunks: list[Chunk] = []
    if retriever is not None:
        query_parts = [failure.stage, failure.status, failure.error or "", failure.last_error_line or ""]
        query = " ".join(part for part in query_parts if part).strip()
        if query:
            hits = retriever.hybrid_search(query, k=k, embedder=embedder)
            chunks = [hit.chunk for hit in hits]

    pool = EvidencePool(
        diffs=dict(diff_pairs),
        chunks={chunk.chunk_id: chunk for chunk in chunks},
    )

    missing_parts: list[str] = []
    if not chunks:
        missing_parts.append(f"no log chunks retrieved for stage '{failure.stage}'")
    if not diff_items:
        missing_parts.append("no baseline diff available")
    if not pool.allowed_ids:
        return _abstain_report(
            run=run,
            baseline_run_id=baseline_run_id,
            failure=failure,
            missing_data=missing_parts
            + [f"collect logs and a baseline for stage '{failure.stage}'"],
            next_check=f"inspecting the logs of stage '{failure.stage}' directly",
        )

    bundle = prompts.build_explanation_prompt(
        run_id=run.run_id,
        baseline_run_id=baseline_run_id,
        pipeline=run.bundle.pipeline,
        stage_rows=table,
        failure_stage=failure.stage,
        failure_status=failure.status,
        failure_error=failure.error,
        failure_last_error_line=failure.last_error_line,
        diff_items=diff_pairs,
        chunks=chunks,
    )

    feedback = ""
    raw_outputs: list[str] = []
    answer: LLMAnswer | None = None
    for attempt in range(1 + max_retries):
        prompt = bundle.full_text if not feedback else f"{bundle.full_text}\n\n{feedback}"
        raw = llm.generate(prompt)
        raw_outputs.append(raw)
        try:
            candidate = _parse_answer(raw)
            problems = validate_answer(
                candidate,
                failure_stage=failure.stage,
                failure_status=failure.status,
                pool=pool,
            )
        except ValueError as exc:
            candidate, problems = None, [str(exc)]
        if candidate is not None and not problems:
            answer = candidate
            break
        LOGGER.warning(
            "prompt_version=%s attempt=%d rejected model output: %s | raw=%r",
            bundle.version,
            attempt + 1,
            "; ".join(problems),
            raw[:2000],
        )
        feedback = (
            "Your previous answer was rejected. Fix these problems and answer again with "
            "only the JSON object:\n- " + "\n- ".join(problems)
        )

    if answer is None:
        raise ExplanationError(
            f"model output failed validation after {1 + max_retries} attempts: "
            + "; ".join(problems),
            raw_outputs=raw_outputs,
            prompt_version=bundle.version,
        )

    evidence_for = _to_findings(answer.evidence_for)
    evidence_against = _to_findings(answer.evidence_against)
    ruled_out = _to_findings(answer.ruled_out)

    # Deterministic abstention gate: a cause must rest on cause-grade evidence.
    if not answer.insufficient_evidence:
        cited = _finding_citation_ids(answer.evidence_for)
        if not any(pool.is_cause_grade(cid) for cid in cited):
            LOGGER.warning(
                "prompt_version=%s abstention gate overrode claimed cause; cited=%s",
                bundle.version,
                sorted(cited),
            )
            missing = list(answer.missing_data)
            missing.append(
                "the cited evidence does not explain the cause (no error signal in cited "
                "log chunks and no clue-level diff), so no cause is asserted"
            )
            return _abstain_report(
                run=run,
                baseline_run_id=baseline_run_id,
                failure=failure,
                missing_data=missing,
                pool=pool,
                evidence_for=evidence_for,
                evidence_against=evidence_against,
                ruled_out=ruled_out,
                next_check=answer.next_check,
            )

    cited_ids = sorted(
        _finding_citation_ids(answer.evidence_for)
        | _finding_citation_ids(answer.evidence_against)
        | _finding_citation_ids(answer.ruled_out)
    )
    citations = [pool.citation_for(cid) for cid in cited_ids]

    missing_data = [redact_text(item) for item in answer.missing_data]
    if answer.insufficient_evidence:
        return Report(
            run_id=run.run_id,
            baseline_run_id=baseline_run_id,
            failure_point=failure.stage,
            failure_status=failure.status,  # type: ignore[arg-type]
            suspected_cause=None,
            confidence=None,
            insufficient_evidence=True,
            evidence_for=evidence_for,
            evidence_against=evidence_against,
            ruled_out=ruled_out,
            missing_data=missing_data or missing_parts,
            next_check=answer.next_check,
            citations=citations,
            generated_at=datetime.now(timezone.utc),
        )

    return Report(
        run_id=run.run_id,
        baseline_run_id=baseline_run_id,
        failure_point=failure.stage,
        failure_status=failure.status,  # type: ignore[arg-type]
        suspected_cause=redact_text(answer.suspected_cause) if answer.suspected_cause else None,
        confidence=answer.confidence,
        insufficient_evidence=False,
        evidence_for=evidence_for,
        evidence_against=evidence_against,
        ruled_out=ruled_out,
        missing_data=missing_data or missing_parts,
        next_check=answer.next_check,
        citations=citations,
        generated_at=datetime.now(timezone.utc),
    )
