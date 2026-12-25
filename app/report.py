"""Fixed report rendering: markdown, plain text and JSON.

The report format is fixed so every run of InfraMind reads the same way:

    # InfraMind report — <run_id>
    Failure point / status / baseline / generated
    ## Verdict            cause, confidence, or "insufficient evidence"
    ## Evidence for       claim + the citations that support it
    ## Evidence against   claim + citations
    ## Ruled out          claim + citations
    ## Missing data
    ## Next check
    ## Citations          every cited item resolved: file:line + quoted text (logs)
                          or field: baseline -> current (diffs)

Every claim line is followed by its resolved citations, so a claim without a
resolvable citation is visible immediately (it renders as ``(unresolved: id)``).
"""

from __future__ import annotations

import json
from typing import Iterable

from app.models import Citation, Finding, Report

VERDICT_ABSTAIN = "Insufficient evidence — no cause asserted."


def _cite_inline(citation: Citation | None, citation_id: str) -> str:
    if citation is None:
        return f"(unresolved: {citation_id})"
    if citation.kind == "log":
        location = citation.path or f"stage {citation.stage}"
        if citation.line is not None:
            location = f"{location}:{citation.line}"
        quote = (citation.text or "").strip().replace("\n", " / ")
        return f'{location} — "{quote}"'
    if citation.kind == "diff":
        return f"diff @ {citation.stage}: {citation.text}"
    return f"{citation.kind} @ {citation.stage}: {citation.text}"


def _finding_lines(finding: Finding, citations: dict[str, Citation]) -> list[str]:
    lines = [f"- {finding.claim}"]
    if not finding.citation_ids:
        lines.append("    (no citation)")
    for cid in finding.citation_ids:
        lines.append(f"    [{cid}] {_cite_inline(citations.get(cid), cid)}")
    return lines


def _findings_section(title: str, findings: Iterable[Finding], citations: dict[str, Citation]) -> list[str]:
    findings = list(findings)
    lines = [f"## {title}"]
    if not findings:
        lines.append("- (none)")
    else:
        for finding in findings:
            lines.extend(_finding_lines(finding, citations))
    lines.append("")
    return lines


def _confidence_text(report: Report) -> str:
    if report.confidence_label:
        return report.confidence_label
    if report.insufficient_evidence:
        return "Low / insufficient"
    if report.confidence is not None:
        if report.confidence >= 0.8:
            return "High"
        if report.confidence >= 0.5:
            return "Medium"
        return "Low / insufficient"
    return "Low / insufficient"


def _baseline_text(report: Report) -> str:
    if report.is_baseline_run:
        return "this run is the baseline; no failure detected."
    if report.baseline_run_id:
        return report.baseline_run_id
    if report.baseline_checked:
        return f"no baseline found (checked: {', '.join(report.baseline_checked)})"
    return "no baseline found"


def _source_text(report: Report) -> str:
    if report.explanation_source == "deterministic":
        return "deterministic (no LLM called)"
    return "llm (explains evidence within deterministic rules and gate)"


def render_markdown(report: Report) -> str:
    """Render the fixed markdown report."""
    citations = report.citation_map()
    lines: list[str] = [f"# InfraMind report — {report.run_id}", ""]
    lines.append(f"- Run ID: {report.run_id}")
    lines.append(f"- Run started: {report.run_started_at or '(unknown)'}")
    lines.append(f"- Baseline: {_baseline_text(report)}")
    lines.append(f"- Failure point: {report.failure_point or '(none)'}")
    lines.append(f"- Failure status: {report.failure_status or '(none)'}")
    lines.append(f"- Explanation source: {_source_text(report)}")
    lines.append(
        f"- Generated: {report.generated_at.isoformat() if report.generated_at else '(unknown)'}"
    )
    lines.append("")

    lines.append("## Verdict")
    if report.failure_point is None and report.suspected_cause:
        lines.append(f"- Suspected cause: {report.suspected_cause}")
        lines.append(f"- Confidence: {_confidence_text(report)}")
    elif report.failure_point is None:
        lines.append("- No failing or stalled stage was detected in this run.")
    elif report.insufficient_evidence:
        lines.append(f"- {VERDICT_ABSTAIN}")
        lines.append("- Confidence: Low / insufficient")
        lines.append(f"- Failure point (deterministic): {report.failure_point} ({report.failure_status})")
    else:
        lines.append(f"- Suspected cause: {report.suspected_cause}")
        lines.append(f"- Confidence: {_confidence_text(report)}")
        lines.append(f"- Failure point: {report.failure_point} ({report.failure_status})")
    lines.append("")

    lines.append("## Diff")
    if report.is_baseline_run:
        lines.append("- this run is the baseline (not compared against itself)")
    elif not report.baseline_run_id:
        lines.append(f"- {_baseline_text(report)}")
    elif report.diff_items:
        for item in report.diff_items:
            lines.append(
                f"- {item.stage} · {item.field}: {item.baseline!r} -> {item.current!r} ({item.severity})"
            )
    else:
        checked = ", ".join(report.diff_checked) if report.diff_checked else (
            "tool versions, config keys, env var names, resource limits, row counts, stage durations"
        )
        lines.append(f"- no differences found (checked: {checked})")
    lines.append("")

    lines.extend(_findings_section("Evidence for", report.evidence_for, citations))
    lines.extend(_findings_section("Evidence against", report.evidence_against, citations))
    lines.extend(_findings_section("Ruled out", report.ruled_out, citations))

    lines.append("## Missing data")
    if report.missing_data:
        lines.extend(f"- {item}" for item in report.missing_data)
    else:
        lines.append("- (none)")
    lines.append("")

    lines.append("## Next check")
    lines.append(f"- {report.next_check}" if report.next_check else "- (none)")
    lines.append("")

    lines.append("## Citations")
    if report.citations:
        for citation in report.citations:
            where = ""
            if citation.kind == "log":
                where = citation.path or f"stage {citation.stage}"
                if citation.line is not None:
                    where += f":{citation.line}"
            elif citation.kind == "diff":
                where = f"diff @ {citation.stage}"
            else:
                where = f"{citation.kind} @ {citation.stage}"
            lines.append(f"- [{citation.id}] ({citation.kind}) {where}")
            if citation.text:
                lines.append(f"    {citation.text.strip()}")
    else:
        lines.append("- (none)")
    lines.append("")
    return "\n".join(lines)


def render_text(report: Report) -> str:
    """Plain-text rendering of the same report (no markdown markers)."""
    citations = report.citation_map()
    lines: list[str] = [f"InfraMind report - {report.run_id}"]
    lines.append(f"run id: {report.run_id}")
    lines.append(f"run started: {report.run_started_at or '(unknown)'}")
    lines.append(f"baseline: {_baseline_text(report)}")
    lines.append(f"failure point: {report.failure_point or '(none)'}")
    lines.append(f"failure status: {report.failure_status or '(none)'}")
    lines.append(f"explanation source: {_source_text(report)}")
    lines.append(
        f"generated: {report.generated_at.isoformat() if report.generated_at else '(unknown)'}"
    )
    if report.failure_point is None:
        lines.append("verdict: no failing or stalled stage detected")
    elif report.insufficient_evidence:
        lines.append(f"verdict: {VERDICT_ABSTAIN}")
        lines.append("confidence: Low / insufficient")
    else:
        lines.append(f"suspected cause: {report.suspected_cause}")
        lines.append(f"confidence: {_confidence_text(report)}")

    lines.append("")
    lines.append("diff:")
    if not report.baseline_run_id:
        lines.append(f"  {_baseline_text(report)}")
    elif report.diff_items:
        for item in report.diff_items:
            lines.append(
                f"  - {item.stage} · {item.field}: {item.baseline!r} -> {item.current!r} ({item.severity})"
            )
    else:
        checked = ", ".join(report.diff_checked) if report.diff_checked else (
            "tool versions, config keys, env var names, resource limits, row counts, stage durations"
        )
        lines.append(f"  no differences found (checked: {checked})")

    for title, findings in (
        ("evidence for", report.evidence_for),
        ("evidence against", report.evidence_against),
        ("ruled out", report.ruled_out),
    ):
        lines.append("")
        lines.append(f"{title}:")
        if not findings:
            lines.append("  (none)")
        for finding in findings:
            lines.append(f"  * {finding.claim}")
            for cid in finding.citation_ids:
                lines.append(f"      [{cid}] {_cite_inline(citations.get(cid), cid)}")

    lines.append("")
    lines.append("missing data:")
    if report.missing_data:
        lines.extend(f"  - {item}" for item in report.missing_data)
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append(f"next check: {report.next_check or '(none)'}")
    return "\n".join(lines)


def render_json(report: Report) -> str:
    """Pretty JSON form of the report."""
    return json.dumps(report.model_dump(mode="json"), indent=2)


def render(report: Report, fmt: str = "markdown") -> str:
    """Render in one of: markdown, text, json, html."""
    if fmt == "markdown":
        return render_markdown(report)
    if fmt == "text":
        return render_text(report)
    if fmt == "json":
        return render_json(report)
    if fmt == "html":
        from app.report_html import render_html

        return render_html(report)
    raise ValueError(f"unknown report format: {fmt}")
