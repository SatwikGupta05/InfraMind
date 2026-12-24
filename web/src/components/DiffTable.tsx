import { useState } from 'react'
import { useWorkspace } from '../context/WorkspaceContext'
import type { Severity } from '../types/inframind'

const SEV_STYLE: Record<Severity, string> = {
  critical: 'text-[var(--fail)] bg-[var(--fail-soft)]',
  warning: 'text-[var(--warn)] bg-[var(--warn-soft)]',
  info: 'text-[var(--fg-muted)] bg-[var(--surface-subtle)]',
}

function fmtValue(val: unknown): string {
  if (val === null || val === undefined) return 'null'
  if (typeof val === 'string') return val
  return JSON.stringify(val)
}

export function DiffTable() {
  const { state, focusDiff } = useWorkspace()
  const [severity, setSeverity] = useState<'all' | Severity>('all')
  const diffs = state.runDetail?.diffs ?? []

  if (!state.selectedBaselineId) {
    return (
      <p className="text-sm text-[var(--fg-subtle)] py-6">
        Select a baseline run in the top bar to compute deterministic diffs.
      </p>
    )
  }

  const filtered = severity === 'all' ? diffs : diffs.filter((d) => d.severity === severity)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-1.5">
        {(['all', 'critical', 'warning', 'info'] as const).map((level) => (
          <button
            key={level}
            type="button"
            onClick={() => setSeverity(level)}
            className={`h-7 px-2.5 rounded-md text-xs font-mono border cursor-pointer transition-colors ${
              severity === level
                ? 'border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]'
                : 'border-[var(--border)] bg-[var(--surface)] text-[var(--fg-subtle)] hover:text-[var(--fg-muted)]'
            }`}
          >
            {level}
          </button>
        ))}
        <span className="ml-auto text-xs font-mono text-[var(--fg-subtle)] tabular-nums">
          {filtered.length} / {diffs.length}
        </span>
      </div>

      {filtered.length === 0 ? (
        <p className="text-sm text-[var(--fg-subtle)] py-4">No differences match this filter.</p>
      ) : (
        <div className="divide-y divide-[var(--border)] border-t border-b border-[var(--border)]">
          {filtered.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => focusDiff(item.id, item.stage)}
              className="w-full text-left py-3.5 px-2 -mx-2 rounded hover:bg-[var(--surface-subtle)]/70 transition-colors cursor-pointer"
            >
              <div className="flex flex-wrap items-center gap-2.5">
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-mono uppercase ${SEV_STYLE[item.severity]}`}>
                  {item.severity}
                </span>
                <span className="text-[13px] font-mono font-medium text-[var(--fg)]">
                  {item.stage} · {item.field}
                </span>
              </div>
              <div className="mt-1.5 grid grid-cols-1 md:grid-cols-2 gap-2 text-xs font-mono">
                <div className="text-[var(--fg-subtle)] break-all">
                  baseline: <span className="text-[var(--fg-muted)]">{fmtValue(item.baseline)}</span>
                </div>
                <div className="text-[var(--fg-subtle)] break-all">
                  current: <span className="text-[var(--fg)]">{fmtValue(item.current)}</span>
                </div>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
