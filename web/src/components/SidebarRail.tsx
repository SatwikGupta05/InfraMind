import { useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  CaretDown,
  CaretRight,
  House,
  Moon,
  Plus,
  Sun,
  TerminalWindow,
  Trash,
  X,
} from '@phosphor-icons/react'
import { useWorkspace } from '../context/WorkspaceContext'
import type { RunSummary } from '../types/inframind'

function StatusDot({ run }: { run: RunSummary }) {
  const color =
    run.failure_status === 'failed'
      ? 'bg-[var(--fail)]'
      : run.failure_status === 'stalled'
        ? 'bg-[var(--warn)]'
        : 'bg-[var(--ok)]'
  return <span className={`w-2 h-2 rounded-full shrink-0 ${color}`} aria-hidden="true" />
}

function RailRow({
  run,
  active,
  onSelect,
  onDelete,
}: {
  run: RunSummary
  active: boolean
  onSelect: () => void
  onDelete?: () => void
}) {
  return (
    <div className="relative group">
      {active && (
        <motion.span
          layoutId="rail-active-bg"
          transition={{ type: 'spring', stiffness: 380, damping: 34 }}
          aria-hidden="true"
          className="absolute inset-0 rounded-md bg-[var(--surface-subtle)] border border-[var(--border-strong)]"
        />
      )}
      <div className="relative flex items-center">
        <button
          type="button"
          onClick={onSelect}
          className="flex-1 min-w-0 px-2.5 py-2 text-left flex items-start gap-2.5 rounded-md transition-colors cursor-pointer"
        >
          <span className="mt-1.5">
            <StatusDot run={run} />
          </span>
          <span className="min-w-0 flex-1">
            <span
              className={`block text-[13.5px] font-mono truncate ${
                active ? 'font-semibold text-[var(--fg)]' : 'text-[var(--fg-muted)] group-hover:text-[var(--fg)]'
              }`}
            >
              {run.run_id}
            </span>
            <span className="block text-[12px] text-[var(--fg-subtle)] truncate mt-0.5">
              {run.failure_point
                ? `${run.failure_point} · ${run.failure_status}`
                : 'all stages ok'}
            </span>
          </span>
        </button>
        {onDelete && (
          <button
            type="button"
            onClick={onDelete}
            title={`Delete ${run.run_id}`}
            aria-label={`Delete uploaded run ${run.run_id}`}
            className="mr-1.5 p-1 rounded text-[var(--fg-subtle)] hover:text-[var(--fail)] opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity cursor-pointer"
          >
            <Trash className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
    </div>
  )
}

function RailContent({
  onGoHome,
  onOpenUpload,
  onCloseMobile,
}: {
  onGoHome: () => void
  onOpenUpload: () => void
  onCloseMobile?: () => void
}) {
  const { state, selectRun, removeUpload, toggleTheme } = useWorkspace()
  const [demoOpen, setDemoOpen] = useState(false)
  const demoRuns = state.runs.filter((r) => r.source === 'demo')
  const uploadedRuns = state.runs.filter((r) => r.source === 'upload')
  const activeIsDemo = demoRuns.some((r) => r.run_id === state.selectedRunId)

  return (
    <div className="flex flex-col h-full">
      <div className="h-16 px-4 flex items-center justify-between border-b border-[var(--border)] shrink-0">
        <button
          type="button"
          onClick={onGoHome}
          className="flex items-center gap-3 text-left cursor-pointer group"
          title="Back to InfraMind overview"
        >
          <span className="w-8 h-8 rounded-lg bg-[var(--accent)] text-[#ffffe3] inline-flex items-center justify-center shrink-0">
            <TerminalWindow className="w-4.5 h-4.5" weight="bold" aria-hidden="true" />
          </span>
          <span className="text-[22px] font-bold tracking-[-0.035em] leading-none text-[var(--fg)] group-hover:text-[var(--accent-text)] transition-colors">
            InfraMind
          </span>
        </button>
        {onCloseMobile && (
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close run navigation"
            className="p-1 rounded text-[var(--fg-subtle)] hover:text-[var(--fg)] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      <div className="p-3 shrink-0">
        <button
          type="button"
          onClick={() => {
            onOpenUpload()
            onCloseMobile?.()
          }}
          className="w-full h-9 px-3 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] hover:border-[var(--accent)] hover:text-[var(--accent)] text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-all cursor-pointer active:scale-[0.98]"
        >
          <Plus className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
          <span>Upload run bundle</span>
        </button>
      </div>

      <nav
        aria-label="Pipeline runs"
        className="flex-1 overflow-y-auto panel-scroll px-3 pb-4 space-y-5"
      >
        <div>
          <button
            type="button"
            onClick={() => setDemoOpen((v) => !v)}
            aria-expanded={demoOpen}
            className="w-full px-2.5 py-2 rounded-md flex items-center justify-between text-[12px] font-mono font-medium text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-subtle)] transition-colors cursor-pointer"
          >
            <span className="inline-flex items-center gap-1.5">
              {demoOpen ? (
                <CaretDown className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
              ) : (
                <CaretRight className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
              )}
              <span>Demo runs ({demoRuns.length})</span>
            </span>
            {activeIsDemo && !demoOpen && (
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--highlight)]" aria-hidden="true" />
            )}
          </button>

          <AnimatePresence initial={false}>
            {demoOpen && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                className="overflow-hidden"
              >
                <div className="pt-1 space-y-0.5">
                  {demoRuns.map((run) => (
                    <RailRow
                      key={run.run_id}
                      run={run}
                      active={state.selectedRunId === run.run_id}
                      onSelect={() => selectRun(run.run_id)}
                    />
                  ))}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <div>
          <div className="px-2.5 mb-1.5 text-[11.5px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
            Uploaded ({uploadedRuns.length})
          </div>
          {uploadedRuns.length === 0 ? (
            <p className="px-2.5 text-[12.5px] text-[var(--fg-subtle)] leading-relaxed">
              Drop a <span className="font-mono">.zip</span> or bundle files to inspect your own
              pipeline.
            </p>
          ) : (
            <div className="space-y-0.5">
              {uploadedRuns.map((run) => (
                <RailRow
                  key={run.run_id}
                  run={run}
                  active={state.selectedRunId === run.run_id}
                  onSelect={() => selectRun(run.run_id)}
                  onDelete={() => void removeUpload(run.run_id)}
                />
              ))}
            </div>
          )}
        </div>
      </nav>

      <div className="px-3 py-2.5 border-t border-[var(--border)] flex items-center justify-between gap-2 text-[11px] font-mono text-[var(--fg-subtle)] shrink-0">
        <span className="inline-flex items-center gap-1.5">
          <span
            className={`w-1.5 h-1.5 rounded-full ${
              state.health ? 'bg-[var(--ok)]' : 'bg-[var(--fg-subtle)]'
            }`}
            aria-hidden="true"
          />
          {state.health ? 'API connected' : 'Connecting'}
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={onGoHome}
            title="Home overview"
            aria-label="Go to home overview"
            className="h-7 w-7 inline-flex items-center justify-center rounded hover:bg-[var(--surface-subtle)] hover:text-[var(--fg)] transition-colors cursor-pointer"
          >
            <House className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={toggleTheme}
            title={`Switch to ${state.theme === 'dark' ? 'light' : 'dark'} theme`}
            aria-label={`Switch to ${state.theme === 'dark' ? 'light' : 'dark'} theme`}
            className="h-7 w-7 inline-flex items-center justify-center rounded hover:bg-[var(--surface-subtle)] hover:text-[var(--fg)] transition-colors cursor-pointer"
          >
            {state.theme === 'dark' ? (
              <Sun className="w-3.5 h-3.5" />
            ) : (
              <Moon className="w-3.5 h-3.5" />
            )}
          </button>
        </div>
      </div>
    </div>
  )
}

export function SidebarRail({
  onGoHome,
  onOpenUpload,
}: {
  onGoHome: () => void
  onOpenUpload: () => void
}) {
  const { state, setMobileMenuOpen } = useWorkspace()

  return (
    <>
      <aside className="hidden lg:flex flex-col w-[232px] shrink-0 border-r border-[var(--border)] bg-[var(--surface)] h-[100svh] sticky top-0">
        <RailContent onGoHome={onGoHome} onOpenUpload={onOpenUpload} />
      </aside>

      <AnimatePresence>
        {state.mobileMenuOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.18 }}
            onClick={() => setMobileMenuOpen(false)}
            className="fixed inset-0 z-40 lg:hidden bg-black/50 backdrop-blur-[2px]"
          >
            <motion.aside
              initial={{ x: -280 }}
              animate={{ x: 0 }}
              exit={{ x: -280 }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              onClick={(e) => e.stopPropagation()}
              className="w-[272px] h-full bg-[var(--surface)] border-r border-[var(--border)]"
            >
              <RailContent
                onGoHome={onGoHome}
                onOpenUpload={onOpenUpload}
                onCloseMobile={() => setMobileMenuOpen(false)}
              />
            </motion.aside>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  )
}
