import { motion } from 'framer-motion'
import { CheckCircle, Clock, MinusCircle, XCircle } from '@phosphor-icons/react'
import { useWorkspace } from '../context/WorkspaceContext'

function formatDuration(seconds: number | null): string {
  if (seconds === null || Number.isNaN(seconds)) return '—'
  if (seconds < 60) return `${seconds.toFixed(seconds % 1 === 0 ? 0 : 1)}s`
  const mins = Math.floor(seconds / 60)
  return `${mins}m ${Math.round(seconds % 60)}s`
}

export function PipelineTimeline() {
  const { state, focusStage } = useWorkspace()
  const stages = state.runDetail?.stages ?? []
  if (stages.length === 0) return null

  const maxDur = Math.max(...stages.map((s) => s.duration_s ?? 0), 1)

  return (
    <section aria-label="Pipeline execution timeline" className="space-y-2.5">
      <div className="flex items-center justify-between text-[11.5px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
        <span>Pipeline timeline ({stages.length} stages)</span>
        <span>Click any stage to inspect logs</span>
      </div>

      <div className="flex items-stretch gap-2 overflow-x-auto pb-2 panel-scroll">
        {stages.map((stage) => {
          const active = state.activeStage === stage.name
          const isSkipped = stage.effective_status === 'skipped'
          const durPct = stage.duration_s
            ? Math.max(8, Math.round((stage.duration_s / maxDur) * 100))
            : 0
          const Icon =
            stage.effective_status === 'success'
              ? CheckCircle
              : stage.effective_status === 'failed'
                ? XCircle
                : stage.effective_status === 'stalled'
                  ? Clock
                  : MinusCircle
          const iconColor =
            stage.effective_status === 'success'
              ? 'text-[var(--ok)]'
              : stage.effective_status === 'failed'
                ? 'text-[var(--fail)]'
                : stage.effective_status === 'stalled'
                  ? 'text-[var(--warn)]'
                  : 'text-[var(--fg-subtle)]'
          const barColor =
            stage.effective_status === 'failed'
              ? 'bg-[var(--fail)]'
              : stage.effective_status === 'stalled'
                ? 'bg-[var(--warn)]'
                : stage.effective_status === 'success'
                  ? 'bg-[var(--ok)]/70'
                  : 'bg-[var(--border-strong)]'

          return (
            <button
              key={stage.name}
              type="button"
              onClick={() => focusStage(stage.name, true)}
              className={`relative shrink-0 min-w-[148px] px-3.5 py-2.5 rounded-lg border text-left transition-colors cursor-pointer active:scale-[0.98] ${
                stage.is_failure_point
                  ? stage.status === 'stalled'
                    ? 'border-[var(--warn-border)] bg-[var(--warn-soft)]'
                    : 'border-[var(--fail-border)] bg-[var(--fail-soft)]'
                  : 'border-[var(--border)] bg-[var(--surface)] hover:border-[var(--border-strong)]'
              } ${isSkipped ? 'opacity-55' : ''}`}
            >
              {active && (
                <motion.span
                  layoutId="timeline-active-ring"
                  transition={{ type: 'spring', stiffness: 360, damping: 32 }}
                  aria-hidden="true"
                  className="absolute inset-0 rounded-lg ring-2 ring-[var(--highlight-border)] pointer-events-none"
                />
              )}
              <div className="flex items-center justify-between gap-2">
                <Icon className={`w-4 h-4 shrink-0 ${iconColor}`} weight="bold" aria-hidden="true" />
                <span className="text-[12px] font-mono tabular-nums text-[var(--fg-subtle)]">
                  {formatDuration(stage.duration_s)}
                </span>
              </div>
              <div className="mt-2 text-[13.5px] font-mono font-semibold text-[var(--fg)] truncate">
                {stage.name}
              </div>
              <div className="mt-2 h-1 w-full rounded-full bg-[var(--bg)]/80 overflow-hidden">
                <div className={`h-full rounded-full ${barColor}`} style={{ width: `${durPct}%` }} />
              </div>
            </button>
          )
        })}
      </div>
    </section>
  )
}
