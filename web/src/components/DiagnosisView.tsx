import { ArrowRight } from '@phosphor-icons/react'
import { useWorkspace } from '../context/WorkspaceContext'
import type { Citation, Finding } from '../types/inframind'
import { CitationChip } from './CitationChip'

function FindingSection({
  title,
  findings,
  citationMap,
}: {
  title: string
  findings: Finding[]
  citationMap: Map<string, Citation>
}) {
  const { state, focusCitation } = useWorkspace()
  if (findings.length === 0) return null

  return (
    <section className="space-y-4">
      <h3 className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
        {title}
      </h3>
      <ol className="divide-y divide-[var(--border)] border-t border-b border-[var(--border)]">
        {findings.map((finding, idx) => (
          <li key={idx} className="py-4 grid grid-cols-[28px_minmax(0,1fr)] gap-3 items-start">
            <span className="font-mono text-xs text-[var(--fg-subtle)] tabular-nums pt-0.5">
              {String(idx + 1).padStart(2, '0')}
            </span>
            <div className="space-y-2.5 min-w-0">
              <p className="text-[14px] leading-relaxed text-[var(--fg)] max-w-[68ch]">
                {finding.claim}
              </p>
              <div className="flex flex-wrap gap-1.5">
                {finding.citation_ids.map((cid) => {
                  const resolved = citationMap.get(cid)
                  return (
                    <CitationChip
                      key={cid}
                      id={cid}
                      kind={resolved?.kind}
                      active={state.evidenceOpen && state.activeCitation?.id === cid}
                      onClick={() => focusCitation(cid, resolved)}
                    />
                  )
                })}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}

export function DiagnosisView() {
  const { state, focusDiff, setWorkbenchTab } = useWorkspace()
  const report = state.analysis?.report

  if (report) {
    const citationMap = new Map(report.citations.map((c) => [c.id, c]))
    return (
      <div className="space-y-8">
        <FindingSection title="Evidence for" findings={report.evidence_for} citationMap={citationMap} />
        <FindingSection title="Evidence against" findings={report.evidence_against} citationMap={citationMap} />
        <FindingSection title="Ruled out" findings={report.ruled_out} citationMap={citationMap} />

        {(report.missing_data.length > 0 || report.next_check) && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-8 pt-2">
            {report.missing_data.length > 0 && (
              <section className="space-y-2">
                <h3 className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
                  Missing data
                </h3>
                <ul className="space-y-1.5 text-sm text-[var(--fg-muted)] leading-relaxed list-disc pl-4">
                  {report.missing_data.map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </section>
            )}
            {report.next_check && (
              <section className="space-y-2">
                <h3 className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
                  Recommended next check
                </h3>
                <p className="text-sm text-[var(--fg)] leading-relaxed max-w-[56ch]">
                  {report.next_check}
                </p>
              </section>
            )}
          </div>
        )}
      </div>
    )
  }

  // Instant Deterministic Snapshot (shown immediately before calling Gemini)
  const importantDiffs = (state.runDetail?.diffs ?? [])
    .filter((d) => d.severity === 'critical' || d.severity === 'warning')
    .slice(0, 6)

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,0.75fr)] gap-8 items-start">
      {/* Failing Stage Log Excerpt */}
      <section className="space-y-3 min-w-0">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
            Failing log excerpt {state.snapshotLogFile ? `· ${state.snapshotLogFile}` : ''}
          </h3>
          <button
            type="button"
            onClick={() => setWorkbenchTab('logs')}
            className="text-[13px] font-medium text-[var(--accent-text)] hover:underline inline-flex items-center gap-1 cursor-pointer"
          >
            <span>Open full log</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>

        <div className="border-t border-b border-[var(--border)] overflow-x-auto panel-scroll">
          {state.snapshotLines.length === 0 ? (
            <p className="py-5 text-xs font-mono text-[var(--fg-subtle)]">
              No log lines recorded for the failing stage.
            </p>
          ) : (
            <div className="py-3 font-mono text-[13px] leading-6">
              {state.snapshotLines.map((line) => {
                const levelColor =
                  line.level === 'ERROR'
                    ? 'text-[var(--fail)]'
                    : line.level === 'WARN'
                      ? 'text-[var(--warn)]'
                      : 'text-[var(--fg-subtle)]'
                return (
                  <div
                    key={line.line_no}
                    className={`px-2 -mx-2 rounded flex gap-3.5 ${
                      line.level === 'ERROR' ? 'bg-[var(--fail-soft)]' : ''
                    }`}
                  >
                    <span className="w-7 shrink-0 text-right select-none text-[var(--fg-subtle)] tabular-nums">
                      {line.line_no}
                    </span>
                    <span className={`w-11 shrink-0 select-none ${levelColor}`}>{line.level}</span>
                    <span className="whitespace-pre-wrap break-all text-[var(--fg)]">
                      {line.message}
                    </span>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </section>

      {/* Top Critical Baseline Diffs */}
      <section className="space-y-3 min-w-0">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
            Key baseline diffs
          </h3>
          <button
            type="button"
            onClick={() => setWorkbenchTab('diffs')}
            className="text-[13px] font-medium text-[var(--accent-text)] hover:underline inline-flex items-center gap-1 cursor-pointer"
          >
            <span>All diffs</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>

        {importantDiffs.length === 0 ? (
          <p className="text-xs text-[var(--fg-subtle)] border-t border-[var(--border)] pt-3">
            No critical or warning diffs against the selected baseline.
          </p>
        ) : (
          <div className="divide-y divide-[var(--border)] border-t border-b border-[var(--border)]">
            {importantDiffs.map((diff) => (
              <button
                key={diff.id}
                type="button"
                onClick={() => focusDiff(diff.id, diff.stage)}
                className="w-full text-left py-3 hover:bg-[var(--surface-subtle)]/60 px-2 -mx-2 rounded transition-colors cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-mono font-medium text-[var(--fg)] truncate">
                    {diff.stage} · {diff.field}
                  </span>
                  <span
                    className={`text-[11px] font-mono uppercase shrink-0 ${
                      diff.severity === 'critical' ? 'text-[var(--fail)]' : 'text-[var(--warn)]'
                    }`}
                  >
                    {diff.severity}
                  </span>
                </div>
                <p className="mt-1 text-[12.5px] font-mono text-[var(--fg-muted)] truncate">
                  {String(diff.baseline ?? 'null')} → {String(diff.current ?? 'null')}
                </p>
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
