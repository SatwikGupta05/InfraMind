import { FileText, GitDiff } from '@phosphor-icons/react'

export function CitationChip({
  id,
  kind,
  active = false,
  onClick,
}: {
  id: string
  kind?: 'log' | 'metric' | 'diff'
  active?: boolean
  onClick: () => void
}) {
  const isDiff = kind === 'diff' || id.startsWith('diff:')
  const Icon = isDiff ? GitDiff : FileText
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-[12px] font-mono transition-all cursor-pointer active:scale-[0.98] ${
        active
          ? 'bg-[var(--highlight-bg)] border-[var(--highlight-border)] text-[var(--highlight-ink)] font-semibold'
          : 'bg-[var(--surface-subtle)] border-[var(--border-strong)] text-[var(--fg-muted)] hover:border-[var(--highlight-border)] hover:text-[var(--accent-text)]'
      }`}
      title={`Inspect ${id}`}
    >
      <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
      <span>{id}</span>
    </button>
  )
}
