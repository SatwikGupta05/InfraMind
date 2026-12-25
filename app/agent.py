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
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app import differ, hypotheses, prompts, stages
from app.chunker import Chunk
from app.models import Citation, ConfidenceLabel, DiffItem, Finding, Report
from app.parser import ParsedRun, get_run_started_at
from app.redact import redact_diff_items, redact_text
from app.retrieve import HybridIndex

LOGGER = logging.getLogger("inframind.agent")

CLUE_DIFF_FIELDS = ("tool_version", "duration_s", "metrics.mem_mb", "metrics.cpu_pct")
CLUE_DIFF_PREFIXES = ("config.",)
CLUE_PATTERN = re.compile(
    r"(memoryerror|out of memory|\boom\b|exit code 137|killed|"
    r"waiting (?:for|on) lock|lock wait|could not acquire lock|blocked by run \d+|"
    r"queued behind|lock on table|\b401\b|unauthorized|password authentication|mismatch|"
    r"missing columns|column missing|schema check failed|schema drift|renamed to|"
    r"valueerror|typeerror|traceback \(most recent call last\)|"
    r"timeout|timed out|permission denied|connection refused|"
    r"connection reset(?: by peer)?|attempt \d+ of \d+|transient)",
    re.IGNORECASE,
)
_STALL_LOCK_RE = re.compile(
    r"(waiting (?:for|on) lock|lock wait|could not acquire lock|blocked by run \d+|"
    r"queued behind|lock on table|deadlock)",
    re.IGNORECASE,
)
# diff fields that describe the failure but never explain a cause
NON_CAUSE_FIELDS = {"status", "error", "metrics.rows", "log_lines", "log_errors", "log_warnings"}


class LLM(Protocol):
    def generate(self, prompt: str) -> str: ...


class GeminiLLM:
    """Gemini text generation via google-genai (client created lazily)."""

    def __init__(self, api_key: str | None = None, model: str | None = None,
                 client: Any | None = None, max_output_tokens: int = 2048,
                 max_api_retries: int = 3) -> None:
        from app.config import get_settings

        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.llm_model
        self._client = client
        self.max_output_tokens = max_output_tokens
        self.max_api_retries = max_api_retries

    @property
    def client(self) -> Any:
        if self._client is None:
            if not self.api_key:
                raise RuntimeError("GEMINI_API_KEY is not set; cannot call Gemini")
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _generate_once(self, prompt: str) -> str:
        kwargs: dict[str, Any] = {"model": self.model, "contents": prompt}
        try:
            from google.genai import types

            kwargs["config"] = types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=self.max_output_tokens,
                response_mime_type="application/json",
            )
        except Exception:  # older SDK without types: still works, just less strict
            pass
        response = self.client.models.generate_content(**kwargs)
        text = getattr(response, "text", None)
        if text is None:
            raise RuntimeError("Gemini returned no text")
        return text

    def generate(self, prompt: str) -> str:
        last_error: Exception | None = None
        for attempt in range(self.max_api_retries):
            try:
                return self._generate_once(prompt)
            except RuntimeError:
                raise
            except Exception as exc:  # transient API errors (429/503/network)
                last_error = exc
                if attempt + 1 < self.max_api_retries:
                    time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"Gemini call failed after {self.max_api_retries} attempts: {last_error}")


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
            raw_lines = chunk.text.splitlines()
            # Match the actual evidence line (1-based within the file), not chunk.start_line.
            chosen_offset = 0
            clue_hits = [
                i for i, line in enumerate(raw_lines) if CLUE_PATTERN.search(line)
            ]
            if clue_hits:
                chosen_offset = clue_hits[-1]
            else:
                err_hits = [
                    i
                    for i, line in enumerate(raw_lines)
                    if re.search(r"\b(ERROR|CRITICAL|FATAL)\b", line)
                ]
                if err_hits:
                    chosen_offset = err_hits[-1]
                else:
                    warn_hits = [
                        i for i, line in enumerate(raw_lines) if re.search(r"\bWARN(?:ING)?\b", line)
                    ]
                    if warn_hits:
                        chosen_offset = warn_hits[-1]
            matched_line_no = chunk.start_line + chosen_offset
            matched_text = raw_lines[chosen_offset] if raw_lines else chunk.text
            return Citation(
                id=citation_id,
                kind="log",
                stage=chunk.stage,
                path=chunk.log_file,
                line=matched_line_no,
                text=matched_text,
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


def _normalize_citation_id(raw: str) -> str:
    """Models often copy the bracketed form shown in the prompt; accept both."""
    cid = raw.strip()
    if len(cid) >= 2 and cid.startswith("[") and cid.endswith("]"):
        cid = cid[1:-1].strip()
    return cid


def _parse_answer(raw: str) -> LLMAnswer:
    try:
        data = json.loads(_strip_json(raw))
    except json.JSONDecodeError as exc:
        raise ValueError(f"answer is not valid JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError("answer must be a JSON object")
    try:
        answer = LLMAnswer.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"answer does not match schema: {exc.errors()[0]['msg']}") from exc
    for bucket in ("evidence_for", "evidence_against", "ruled_out"):
        for finding in getattr(answer, bucket):
            finding.citation_ids = [_normalize_citation_id(cid) for cid in finding.citation_ids]
    return answer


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


def derive_confidence_label(
    *,
    insufficient_evidence: bool,
    cited_ids: Sequence[str],
    pool: EvidencePool,
    failure_status: str | None = None,
    diff_items: Sequence[DiffItem] = (),
) -> ConfidenceLabel:
    """Map evidence strength to the documented rubric label (no free float).

    - High: direct error mechanism named in the cited log text (or error field).
      For stall/lock claims, a baseline duration outlier (>= 2x) is required to
      corroborate High; if duration is normal or unavailable, cap at Medium.
    - Medium: correlated change (tool_version, config.*, memory, CPU) without direct log proof.
    - Low / insufficient: timing overlap only, key logs missing, or abstained.
    """
    if insufficient_evidence:
        return "Low / insufficient"
    has_direct_log = any(
        cid in pool.chunks and bool(CLUE_PATTERN.search(pool.chunks[cid].text))
        for cid in cited_ids
    )
    has_direct_error_diff = any(
        cid in pool.diffs
        and pool.diffs[cid].field == "error"
        and bool(CLUE_PATTERN.search(str(pool.diffs[cid].current or "")))
        for cid in cited_ids
    )
    is_stall_claim = failure_status == "stalled" or any(
        cid in pool.chunks and bool(_STALL_LOCK_RE.search(pool.chunks[cid].text))
        for cid in cited_ids
    )
    if has_direct_log or has_direct_error_diff:
        if is_stall_claim:
            has_duration_outlier = any(
                d.field == "duration_s" and d.severity in ("warning", "critical")
                for d in diff_items
            )
            return "High" if has_duration_outlier else "Medium"
        return "High"
    has_correlated_diff = any(
        cid in pool.diffs
        and pool.diffs[cid].severity != "info"
        and pool.diffs[cid].field in ("tool_version", "metrics.mem_mb", "metrics.cpu_pct")
        or (cid in pool.diffs and pool.diffs[cid].field.startswith(CLUE_DIFF_PREFIXES))
        for cid in cited_ids
    )
    if has_correlated_diff:
        return "Medium"
    return "Low / insufficient"


def _baseline_checked(run: ParsedRun, baseline_run_id: str | None) -> list[str]:
    if baseline_run_id is not None:
        return []
    checked: list[str] = []
    if run.bundle.pipeline:
        checked.append(f"{run.bundle.pipeline}__good")
    checked.append("explicit --baseline")
    return checked


def _abstain_report(
    *,
    run: ParsedRun,
    baseline_run_id: str | None,
    failure: stages.FirstFailure | None,
    missing_data: list[str],
    pool: EvidencePool | None = None,
    diff_items: Sequence[DiffItem] = (),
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
        run_started_at=get_run_started_at(run),
        baseline_run_id=baseline_run_id,
        baseline_checked=_baseline_checked(run, baseline_run_id),
        explanation_source="deterministic" if pool is None else "llm",
        failure_point=failure.stage if failure else None,
        failure_status=failure.status if failure else None,  # type: ignore[arg-type]
        suspected_cause=None,
        confidence=None,
        confidence_label="Low / insufficient",
        insufficient_evidence=True,
        diff_items=list(diff_items),
        diff_checked=list(differ.DIFF_CHECKED_CATEGORIES),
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
    abstention_gate: bool = True,
) -> Report:
    """Produce a cited Report for ``run``.

    ``abstention_gate=False`` disables only the post-answer gate (used by the evals
    ablation to measure false confidence); the model's own abstention and the
    no-evidence pre-gate stay active.
    """
    table = stages.build_stage_table(run)
    failure = stages.find_first_failure(table, run)
    baseline_run_id = baseline.run_id if baseline is not None else None

    if failure is None:
        is_self = bool(run.bundle.pipeline and run.run_id == f"{run.bundle.pipeline}__good")
        diff_items = (
            redact_diff_items(differ.diff_runs(run, baseline))
            if (baseline is not None and not is_self)
            else []
        )
        slowdowns = [
            d for d in diff_items if d.field == "duration_s" and d.severity in ("warning", "critical")
        ]
        evidence_for = [
            Finding(
                claim=(
                    f"Stage '{d.stage}' duration jumped from {d.baseline}s to {d.current}s "
                    f"({d.note or 'significant slowdown'})."
                ),
                citation_ids=[differ.diff_item_id(d)],
            )
            for d in slowdowns
        ]
        citations = [
            Citation(
                id=differ.diff_item_id(d),
                kind="diff",
                stage=d.stage,
                text=f"{d.field}: {d.baseline!r} -> {d.current!r} ({d.severity})",
            )
            for d in slowdowns
        ]
        next_check = (
            f"profile stage '{slowdowns[0].stage}' to investigate why duration rose from "
            f"{slowdowns[0].baseline}s to {slowdowns[0].current}s"
            if slowdowns
            else "none: all stages succeeded"
        )
        return Report(
            run_id=run.run_id,
            run_started_at=get_run_started_at(run),
            baseline_run_id=None if is_self else baseline_run_id,
            baseline_checked=[] if is_self else _baseline_checked(run, baseline_run_id),
            is_baseline_run=is_self,
            explanation_source="deterministic",
            failure_point=None,
            failure_status=None,
            suspected_cause=(
                f"Performance regression: stage '{slowdowns[0].stage}' slowed from "
                f"{slowdowns[0].baseline}s to {slowdowns[0].current}s."
                if slowdowns
                else None
            ),
            confidence=None,
            confidence_label="Medium" if slowdowns else None,
            insufficient_evidence=False,
            diff_items=diff_items,
            diff_checked=list(differ.DIFF_CHECKED_CATEGORIES),
            evidence_for=evidence_for,
            missing_data=[],
            next_check=next_check,
            citations=citations,
            generated_at=datetime.now(timezone.utc),
        )

    diff_items: list[DiffItem] = []
    if baseline is not None:
        diff_items = redact_diff_items(differ.diff_runs(run, baseline))
    diff_pairs = [(differ.diff_item_id(item), item) for item in diff_items]
    rule_results = hypotheses.evaluate_rules(run, baseline, failure, diff_items)
    rule_ruled_out = [
        Finding(claim=r.format_line(), citation_ids=[])
        for r in rule_results
        if r.status == "not_fired"
    ]
    rule_not_checkable = [
        r.format_line() for r in rule_results if r.status == "not_checkable"
    ]

    chunks: list[Chunk] = []
    if retriever is not None:
        query_parts = [failure.stage, failure.status, failure.error or "", failure.last_error_line or ""]
        query = " ".join(part for part in query_parts if part).strip()
        if query:
            hits = retriever.hybrid_search(query, k=k, embedder=embedder)
            chunks = [hit.chunk for hit in hits]
        if not chunks:
            # BM25Okapi returns <= 0 IDF when a run has only 1 chunk (e.g. short log);
            # keep failing-stage chunks directly so single-chunk runs still cite logs.
            chunks = [c for c in retriever.chunks if c.stage == failure.stage][:k]
        # Always include upstream ancestor chunks that carry a concrete clue (e.g. WARN renamed column).
        seen_ids = {c.chunk_id for c in chunks}
        for c in retriever.chunks:
            if c.stage == failure.stage or c.chunk_id in seen_ids:
                continue
            if CLUE_PATTERN.search(c.text):
                chunks.append(c)
                seen_ids.add(c.chunk_id)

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
            + rule_not_checkable
            + [f"collect logs and a baseline for stage '{failure.stage}'"],
            diff_items=diff_items,
            ruled_out=rule_ruled_out,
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
    model_ruled_out = _to_findings(answer.ruled_out)
    existing_claims = {f.claim.lower() for f in model_ruled_out}
    ruled_out = list(model_ruled_out) + [
        rf for rf in rule_ruled_out if rf.claim.lower() not in existing_claims
    ]

    # Deterministic abstention gate: a cause must rest on cause-grade evidence.
    if abstention_gate and not answer.insufficient_evidence:
        cited = _finding_citation_ids(answer.evidence_for)
        if not any(pool.is_cause_grade(cid) for cid in cited):
            LOGGER.warning(
                "prompt_version=%s abstention gate overrode claimed cause; cited=%s",
                bundle.version,
                sorted(cited),
            )
            missing = list(answer.missing_data) + rule_not_checkable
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
                diff_items=diff_items,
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
    for item in rule_not_checkable:
        if item not in missing_data:
            missing_data.append(item)

    confidence_label = derive_confidence_label(
        insufficient_evidence=answer.insufficient_evidence,
        cited_ids=list(_finding_citation_ids(answer.evidence_for)),
        pool=pool,
        failure_status=failure.status,
        diff_items=diff_items,
    )

    if answer.insufficient_evidence:
        return Report(
            run_id=run.run_id,
            run_started_at=get_run_started_at(run),
            baseline_run_id=baseline_run_id,
            baseline_checked=_baseline_checked(run, baseline_run_id),
            failure_point=failure.stage,
            failure_status=failure.status,  # type: ignore[arg-type]
            suspected_cause=None,
            confidence=None,
            confidence_label="Low / insufficient",
            insufficient_evidence=True,
            diff_items=diff_items,
            diff_checked=list(differ.DIFF_CHECKED_CATEGORIES),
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
        run_started_at=get_run_started_at(run),
        baseline_run_id=baseline_run_id,
        baseline_checked=_baseline_checked(run, baseline_run_id),
        failure_point=failure.stage,
        failure_status=failure.status,  # type: ignore[arg-type]
        suspected_cause=redact_text(answer.suspected_cause) if answer.suspected_cause else None,
        confidence=None,
        confidence_label=confidence_label,
        insufficient_evidence=False,
        diff_items=diff_items,
        diff_checked=list(differ.DIFF_CHECKED_CATEGORIES),
        evidence_for=evidence_for,
        evidence_against=evidence_against,
        ruled_out=ruled_out,
        missing_data=missing_data or missing_parts,
        next_check=answer.next_check,
        citations=citations,
        generated_at=datetime.now(timezone.utc),
    )
