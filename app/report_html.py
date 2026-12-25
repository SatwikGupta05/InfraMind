"""Self-contained HTML report (no external assets, no JavaScript required).

The HTML mirrors the fixed markdown report: same sections, same order, every
claim followed by its citations. Each citation referenced by a claim links to
its entry in the final Citations section (``#cite-N``), and citation ids keep
their meaning. All text is HTML-escaped, so log quotes containing ``<script>``
or ``&`` render as text.

Nothing is loaded from the network: one inline ``<style>`` block, no scripts,
no fonts, no images. The output is a single ``.html`` file that can be opened
offline or attached to a ticket.
"""

from __future__ import annotations

from html import escape

from app.models import Citation, Finding, Report

_CSS = """
:root { color-scheme: light dark; }
body { font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
       max-width: 960px; margin: 2rem auto; padding: 0 1rem; line-height: 1.45;
       color: #1d1d1f; background: #ffffff; }
@media (prefers-color-scheme: dark) {
  body { color: #e8e8ea; background: #16171a; }
  .card { background: #1f2126; border-color: #33363d; }
  .meta { color: #a3a7b0; }
  a { color: #7fb2ff; }
  code, .quote { background: #262931; }
  .badge-critical { background: #4a1f1f; color: #ffb3b3; }
  .badge-warning { background: #4a3a1a; color: #ffd58a; }
  .badge-info { background: #1f3350; color: #a9c9ff; }
}
h1 { font-size: 1.5rem; margin-bottom: 0.25rem; }
h2 { font-size: 1.1rem; margin-top: 1.8rem; border-bottom: 1px solid #8884; padding-bottom: 0.2rem; }
.meta { color: #55585f; font-size: 0.9rem; margin: 0.15rem 0; }
.card { border: 1px solid #d9dbe0; border-radius: 8px; padding: 0.9rem 1rem; margin: 1rem 0;
        background: #fafafa; }
.verdict-cause { font-size: 1.05rem; font-weight: 600; }
.verdict-abstain { font-weight: 600; }
.muted { color: #888b93; font-style: italic; }
ul.findings { padding-left: 1.2rem; }
ul.findings > li { margin: 0.55rem 0; }
.cites { margin: 0.25rem 0 0 0; padding-left: 0.2rem; list-style: none; font-size: 0.9rem; }
.cites li { margin: 0.15rem 0; }
.cid { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
.quote { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 0.85rem;
         background: #f0f1f4; padding: 0.05rem 0.25rem; border-radius: 3px;
         white-space: pre-wrap; word-break: break-word; }
.badge { display: inline-block; font-size: 0.75rem; padding: 0.05rem 0.4rem; border-radius: 4px;
         margin-left: 0.3rem; }
.badge-critical { background: #fbdede; color: #8a1f1f; }
.badge-warning { background: #fdeac4; color: #7a5200; }
.badge-info { background: #dbe8fb; color: #1f3f73; }
ol.citation-list { padding-left: 1.2rem; }
ol.citation-list li { margin: 0.5rem 0; }
a { color: #1a5fd0; text-decoration: none; }
a:hover { text-decoration: underline; }
"""

_VERDICT_ABSTAIN = "Insufficient evidence — no cause asserted."


def _esc(value: object) -> str:
    return escape("" if value is None else str(value), quote=True)


def _citation_text(citation: Citation) -> str:
    if citation.kind == "log":
        where = citation.path or f"stage {citation.stage}"
        if citation.line is not None:
            where = f"{where}:{citation.line}"
        parts = [f"<code>{_esc(where)}</code>"]
        if citation.text:
            parts.append(f'<div class="quote">{_esc(citation.text.strip())}</div>')
        return " ".join(parts)
    if citation.kind == "diff":
        return (
            f"diff @ <strong>{_esc(citation.stage)}</strong>: "
            f"<code>{_esc(citation.text)}</code>"
        )
    return f"{_esc(citation.kind)} @ <strong>{_esc(citation.stage)}</strong>: {_esc(citation.text)}"


def _finding_html(
    finding: Finding,
    citations: dict[str, Citation],
    anchors: dict[str, str],
) -> str:
    cite_items: list[str] = []
    if not finding.citation_ids:
        cite_items.append('<li class="muted">(no citation)</li>')
    for cid in finding.citation_ids:
        citation = citations.get(cid)
        anchor = anchors.get(cid)
        if citation is None or anchor is None:
            cite_items.append(
                f'<li><span class="cid">[{_esc(cid)}]</span> '
                f'<span class="muted">(unresolved: {_esc(cid)})</span></li>'
            )
            continue
        cite_items.append(
            f'<li><a href="#{_esc(anchor)}"><span class="cid">[{_esc(cid)}]</span></a> '
            f"{_citation_text(citation)}</li>"
        )
    return (
        f"<li>{_esc(finding.claim)}"
        f'<ul class="cites">{"".join(cite_items)}</ul></li>'
    )


def _findings_section(
    title: str,
    findings: list[Finding],
    citations: dict[str, Citation],
    anchors: dict[str, str],
) -> str:
    if not findings:
        body = '<p class="muted">(none)</p>'
    else:
        items = "".join(_finding_html(f, citations, anchors) for f in findings)
        body = f'<ul class="findings">{items}</ul>'
    return f"<section><h2>{_esc(title)}</h2>{body}</section>"


def render_html(report: Report) -> str:
    """Render the fixed report as one self-contained HTML document."""
    citations = report.citation_map()
    anchors = {c.id: f"cite-{index}" for index, c in enumerate(report.citations, start=1)}

    baseline_text = (
        "this run is the baseline; no failure detected."
        if report.is_baseline_run
        else (
            report.baseline_run_id
            if report.baseline_run_id
            else (
                f"no baseline found (checked: {', '.join(report.baseline_checked)})"
                if report.baseline_checked
                else "no baseline found"
            )
        )
    )
    source_text = (
        "deterministic (no LLM called)"
        if report.explanation_source == "deterministic"
        else "llm (explains evidence within deterministic rules and gate)"
    )
    generated = report.generated_at.isoformat() if report.generated_at else "(unknown)"
    meta = (
        f'<p class="meta">Run ID: {_esc(report.run_id)}</p>'
        f'<p class="meta">Run started: {_esc(report.run_started_at or "(unknown)")}</p>'
        f'<p class="meta">Baseline: {_esc(baseline_text)}</p>'
        f'<p class="meta">Failure point: {_esc(report.failure_point or "(none)")}</p>'
        f'<p class="meta">Failure status: {_esc(report.failure_status or "(none)")}</p>'
        f'<p class="meta">Explanation source: {_esc(source_text)}</p>'
        f'<p class="meta">Generated: {_esc(generated)}</p>'
    )

    if report.failure_point is None:
        verdict = (
            '<div class="card"><p class="verdict-cause">No failing or stalled stage '
            "was detected in this run.</p></div>"
        )
    elif report.insufficient_evidence:
        verdict = (
            '<div class="card"><p class="verdict-abstain">'
            f"{_esc(_VERDICT_ABSTAIN)}</p>"
            '<p class="meta">Confidence: Low / insufficient</p>'
            f'<p class="meta">Failure point (deterministic): {_esc(report.failure_point)} '
            f"({_esc(report.failure_status)})</p></div>"
        )
    else:
        conf_label = report.confidence_label or "Low / insufficient"
        verdict = (
            '<div class="card">'
            f'<p class="verdict-cause">Suspected cause: {_esc(report.suspected_cause)}</p>'
            f'<p class="meta">Confidence: {_esc(conf_label)}</p>'
            f'<p class="meta">Failure point: {_esc(report.failure_point)} '
            f"({_esc(report.failure_status)})</p></div>"
        )

    if not report.baseline_run_id:
        diff_html = f'<p class="muted">{_esc(baseline_text)}</p>'
    elif report.diff_items:
        diff_rows = "".join(
            f"<li><code>{_esc(d.stage)} · {_esc(d.field)}</code>: "
            f"{_esc(repr(d.baseline))} &rarr; {_esc(repr(d.current))} "
            f'<span class="badge badge-{_esc(d.severity)}">{_esc(d.severity)}</span></li>'
            for d in report.diff_items
        )
        diff_html = f"<ul>{diff_rows}</ul>"
    else:
        checked = ", ".join(report.diff_checked) if report.diff_checked else (
            "tool versions, config keys, env var names, resource limits, row counts, stage durations"
        )
        diff_html = f'<p class="muted">no differences found (checked: {_esc(checked)})</p>'

    sections = [
        f"<section><h2>Diff</h2>{diff_html}</section>",
        _findings_section("Evidence for", report.evidence_for, citations, anchors),
        _findings_section("Evidence against", report.evidence_against, citations, anchors),
        _findings_section("Ruled out", report.ruled_out, citations, anchors),
    ]

    if report.missing_data:
        missing = "".join(f"<li>{_esc(item)}</li>" for item in report.missing_data)
        missing_html = f"<ul>{missing}</ul>"
    else:
        missing_html = '<p class="muted">(none)</p>'
    sections.append(f"<section><h2>Missing data</h2>{missing_html}</section>")
    sections.append(
        "<section><h2>Next check</h2>"
        f'<p>{_esc(report.next_check or "(none)")}</p></section>'
    )

    if report.citations:
        cite_items = []
        for citation in report.citations:
            anchor = anchors[citation.id]
            cite_items.append(
                f'<li id="{_esc(anchor)}"><span class="cid">[{_esc(citation.id)}]</span> '
                f'({_esc(citation.kind)}) {_citation_text(citation)}</li>'
            )
        cites_html = f'<ol class="citation-list">{"".join(cite_items)}</ol>'
    else:
        cites_html = '<p class="muted">(none)</p>'
    sections.append(f"<section><h2>Citations</h2>{cites_html}</section>")

    title = f"InfraMind report — {report.run_id}"
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n<body>\n"
        f"<header><h1>{_esc(title)}</h1>{meta}</header>\n"
        f"<section><h2>Verdict</h2>{verdict}</section>\n"
        + "\n".join(sections)
        + "\n</body>\n</html>\n"
    )
