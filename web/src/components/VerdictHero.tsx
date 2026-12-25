import { useState } from 'react'
import { motion } from 'framer-motion'
import {
  CaretDown,
  CheckCircle,
  DownloadSimple,
  ShieldWarning,
  XCircle,
} from '@phosphor-icons/react'
import { exportReport } from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import type { DiffEntry, ExportFormat } from '../types/inframind'
import { VerdictSkeleton } from './Skeletons'

interface DeltaRow {
  label: string
  baseText: string
  currText: string
  pct: number
  tone: 'fail' | 'warn' | 'accent'
}

function buildMetricDeltas(diffs: DiffEntry[], failureStage: string | null): DeltaRow[] {
  const rows: DeltaRow[] = []
  const interesting = ['metrics.mem_mb', 'duration_s', 'metrics.cpu_pct', 'log_errors']
  for (const field of interesting) {
    const match = diffs.find(
      (d) =>
        d.field === field &&
        (failureStage ? d.stage === failureStage : true) &&
        typeof d.baseline === 'number' &&
        typeof d.current === 'number',
    )
    if (!match) continue
    const b = match.baseline as number
    const c = match.current as number
    const maxVal = Math.max(b, c, 1)
    const pct = Math.min(100, Math.max(8, Math.round((c / maxVal) * 100)))
    const label =
      field === 'metrics.mem_mb'
        ? 'MEMORY'
        : field === 'duration_s'
          ? 'DURATION'
          : field === 'metrics.cpu_pct'
            ? 'CPU'
            : 'LOG ERRORS'
    const unit =
      field === 'metrics.mem_mb' ? ' MB' : field === 'duration_s' ? 's' : field === 'metrics.cpu_pct' ? '%' : ''
    rows.push({
      label,
      baseText: `${b}${unit}`,
      currText: `${c}${unit}`,
      pct,
      tone:
        match.severity === 'critical'
          ? 'fail'
          : match.severity === 'warning'
            ? 'warn'
            : 'accent',
    })
  }
  return rows
}

export function VerdictHero() {
  const { state, runAnalysis } = useWorkspace()
  const [exportOpen, setExportOpen] = useState(false)
  const [exporting, setExporting] = useState(false)

  if (state.analyzing || (state.loadingDetail && !state.runDetail)) {
    return <VerdictSkeleton />
  }

  const report = state.analysis?.report
  const detail = state.runDetail
  if (!detail) return null

  const failureStage = report?.failure_point ?? detail.first_failure?.stage ?? null
  const deltas = buildMetricDeltas(detail.diffs, failureStage)

  const handleExport = async (format: ExportFormat) => {
    if (!report) return
    setExporting(true)
    setExportOpen(false)
    try {
      await exportReport(report, format)
    } finally {
      setExporting(false)
    }
  }

  const isClean = failureStage === null
  const isAbstain = Boolean(report?.insufficient_evidence)
  const borderColor = isClean
    ? 'border-[var(--ok)]'
    : isAbstain
      ? 'border-[var(--warn)]'
      : 'border-[var(--fail)]'

  return (
    <motion.section
      key={`${detail.run_id}-${report ? 'analyzed' : 'snap'}`}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
      className="grid grid-cols-1 xl:grid-cols-[minmax(0,7fr)_minmax(280px,5fr)] gap-8 xl:gap-12 items-start"
    >
      <div className={`border-l-2 ${borderColor} pl-5 space-y-2.5 min-w-0`}>
        <div className="flex flex-wrap items-center gap-2 text-[12px] font-mono uppercase tracking-wider">
          {isClean ? (
            <span className="inline-flex items-center gap-1.5 text-[var(--ok)]">
              <CheckCircle className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
              Clean pipeline run
            </span>
          ) : isAbstain ? (
            <span className="inline-flex items-center gap-1.5 text-[var(--warn)]">
              <ShieldWarning className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
              Insufficient evidence — abstained
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 text-[var(--fail)]">
              <XCircle className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
              {report ? 'Root-cause verdict' : 'Deterministic failure point'}
            </span>
          )}
          {state.analysis && (
            <span className="text-[var(--fg-subtle)] tabular-nums">
              · {state.analysis.mode} · {Math.round(state.analysis.latency_ms)} ms
            </span>
          )}
        </div>

        <h1 className="text-2xl sm:text-[1.75rem] font-semibold tracking-[-0.03em] leading-[1.2] text-[var(--fg)]">
          {isClean
            ? 'All pipeline stages completed cleanly.'
            : isAbstain
              ? 'Logs do not explain why this stage failed.'
              : report?.suspected_cause
                ? report.suspected_cause
                : (
                  <>
                    Stage <span className="font-mono">{failureStage}</span>{' '}
                    {detail.first_failure?.status}
                  </>
                )}
        </h1>

        {!report && detail.first_failure?.last_error_line && (
          <p className="text-sm font-mono text-[var(--fg-muted)] break-words leading-relaxed max-w-[65ch]">
            {detail.first_failure.last_error_line}
          </p>
        )}

        <div className="pt-1 flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px] font-mono text-[var(--fg-subtle)]">
          {failureStage && (
            <span>
              Stage:{' '}
              <strong className="text-[var(--fg)]">
                {failureStage} ({report?.failure_status ?? detail.first_failure?.status})
              </strong>
            </span>
          )}
          {report && !isAbstain && (
            <span>
              Confidence:{' '}
              <strong className="text-[var(--fg)]">
                {report.confidence_label ?? 'Low / insufficient'}
              </strong>
            </span>
          )}
          {detail.baseline_run_id && (
            <span>
              Baseline: <strong className="text-[var(--fg-muted)]">{detail.baseline_run_id}</strong>
            </span>
          )}
        </div>

        <div className="pt-2 flex flex-wrap items-center gap-2.5">
          {!report && !isClean && (
            <button
              type="button"
              onClick={() => void runAnalysis()}
              disabled={state.analyzing}
              className="h-9 px-4 rounded-md border border-[var(--highlight-border)] bg-[var(--highlight-bg)] text-[var(--highlight-ink)] hover:opacity-90 text-[13px] font-semibold transition-opacity cursor-pointer active:scale-[0.98]"
            >
              Generate cited explanation
            </button>
          )}
          {report && (
            <div className="relative">
              <button
                type="button"
                disabled={exporting}
                onClick={() => setExportOpen((v) => !v)}
                className="h-8 px-3 inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] text-xs font-medium cursor-pointer active:scale-[0.98]"
              >
                <DownloadSimple className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Export report</span>
                <CaretDown className="w-3 h-3" aria-hidden="true" />
              </button>
              {exportOpen && (
                <div
                  role="menu"
                  className="refract-panel absolute left-0 mt-1.5 w-40 rounded-lg py-1 z-30"
                >
                  {(['markdown', 'json', 'html'] as ExportFormat[]).map((fmt) => (
                    <button
                      key={fmt}
                      type="button"
                      role="menuitem"
                      onClick={() => void handleExport(fmt)}
                      className="w-full text-left px-3 py-1.5 text-xs hover:bg-[var(--surface-subtle)] cursor-pointer capitalize"
                    >
                      {fmt === 'html' ? 'HTML (standalone)' : fmt}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {state.health && !state.health.has_gemini_key && (
            <span className="text-[11px] font-mono text-[var(--warn)]">
              No GEMINI_API_KEY — inspect mode active
            </span>
          )}
        </div>
      </div>

      {/* Real Computed Baseline Delta Bars */}
      <div className="space-y-3 pt-1">
        <div className="flex items-center justify-between text-[11.5px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
          <span>Baseline delta ({failureStage ?? 'run'})</span>
          <span>{detail.diffs.length} total diffs</span>
        </div>
        {deltas.length === 0 ? (
          <p className="text-[13px] text-[var(--fg-subtle)] font-mono border-t border-[var(--border)] pt-3">
            {detail.baseline_run_id
              ? 'No numeric metric spikes detected on this stage.'
              : 'Select a baseline run to compare metrics.'}
          </p>
        ) : (
          <div className="space-y-3 border-t border-[var(--border)] pt-3">
            {deltas.map((row) => {
              const barColor =
                row.tone === 'fail'
                  ? 'bg-[var(--fail)]'
                  : row.tone === 'warn'
                    ? 'bg-[var(--warn)]'
                    : 'bg-[var(--accent)]'
              const textColor =
                row.tone === 'fail'
                  ? 'text-[var(--fail)]'
                  : row.tone === 'warn'
                    ? 'text-[var(--warn)]'
                    : 'text-[var(--fg)]'
              return (
                <div key={row.label} className="space-y-1.5">
                  <div className="flex items-center justify-between text-[12.5px] font-mono">
                    <span className="text-[var(--fg-subtle)]">{row.label}</span>
                    <span className="tabular-nums">
                      <span className="text-[var(--fg-subtle)]">{row.baseText}</span>
                      <span className="mx-1.5 text-[var(--fg-subtle)]">→</span>
                      <strong className={textColor}>{row.currText}</strong>
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-[var(--surface-subtle)] overflow-hidden">
                    <motion.div
                      initial={{ width: 0 }}
                      animate={{ width: `${row.pct}%` }}
                      transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
                      className={`h-full rounded-full ${barColor}`}
                    />
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </motion.section>
  )
}
