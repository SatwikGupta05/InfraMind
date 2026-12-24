import { CheckCircle, Clock, MinusCircle, XCircle } from '@phosphor-icons/react'
import type { StageStatus } from '../types/inframind'

const STYLES: Record<StageStatus, { color: string; bg: string; label: string }> = {
  success: { color: 'text-[var(--ok)]', bg: 'bg-[var(--ok-soft)]', label: 'ok' },
  failed: { color: 'text-[var(--fail)]', bg: 'bg-[var(--fail-soft)]', label: 'failed' },
  stalled: { color: 'text-[var(--warn)]', bg: 'bg-[var(--warn-soft)]', label: 'stalled' },
  skipped: {
    color: 'text-[var(--fg-subtle)]',
    bg: 'bg-[var(--surface-subtle)]',
    label: 'skipped',
  },
}

export function StageBadge({ status, compact = false }: { status: StageStatus; compact?: boolean }) {
  const style = STYLES[status] ?? STYLES.skipped
  const Icon =
    status === 'success'
      ? CheckCircle
      : status === 'failed'
        ? XCircle
        : status === 'stalled'
          ? Clock
          : MinusCircle

  return (
    <span
      className={`inline-flex items-center gap-1 rounded font-medium font-mono leading-none ${
        compact ? 'px-1.5 py-0.5 text-[10px]' : 'px-2 py-1 text-[11px]'
      } ${style.color} ${style.bg}`}
    >
      <Icon className={compact ? 'w-3 h-3 shrink-0' : 'w-3.5 h-3.5 shrink-0'} weight="bold" aria-hidden="true" />
      <span>{style.label}</span>
    </span>
  )
}
