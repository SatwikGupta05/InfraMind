import { List, Play, ShieldCheck } from '@phosphor-icons/react'
import { useWorkspace } from '../context/WorkspaceContext'

export function TopHeader() {
  const {
    state,
    selectBaseline,
    setMode,
    setAbstentionGate,
    runAnalysis,
    setMobileMenuOpen,
  } = useWorkspace()

  const canAnalyze = Boolean(state.selectedRunId) && !state.loadingDetail && !state.analyzing

  return (
    <header className="sticky top-0 z-20 h-14 px-4 lg:px-8 border-b border-[var(--border)] bg-[var(--bg)]/85 backdrop-blur-md flex items-center justify-between gap-3">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={() => setMobileMenuOpen(true)}
          aria-label="Open run navigation"
          className="lg:hidden h-8 w-8 inline-flex items-center justify-center rounded-md border border-[var(--border)] bg-[var(--surface)] text-[var(--fg-muted)] cursor-pointer shrink-0"
        >
          <List className="w-4 h-4" />
        </button>

        <div className="flex items-center gap-2 min-w-0">
          <span className="text-[14px] font-mono font-semibold text-[var(--fg)] truncate">
            {state.selectedRunId ?? 'Select a run'}
          </span>
          {state.runDetail?.pipeline && (
            <span className="hidden sm:inline text-xs font-mono text-[var(--fg-subtle)] truncate">
              · {state.runDetail.pipeline}
            </span>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <label htmlFor="baseline-picker" className="hidden md:inline text-[11px] font-mono text-[var(--fg-subtle)]">
          vs
        </label>
        <select
          id="baseline-picker"
          aria-label="Baseline run"
          value={state.selectedBaselineId ?? ''}
          onChange={(e) => selectBaseline(e.target.value || null)}
          disabled={state.loadingRuns || state.runs.length === 0}
          className="hidden sm:block h-8 px-2 text-xs font-mono rounded-md border border-[var(--border)] bg-[var(--surface)] text-[var(--fg)] max-w-[156px]"
        >
          <option value="">No baseline</option>
          {state.runs
            .filter((r) => r.run_id !== state.selectedRunId)
            .map((run) => (
              <option key={run.run_id} value={run.run_id}>
                {run.run_id}
              </option>
            ))}
        </select>

        <div
          role="group"
          aria-label="Retrieval mode"
          className="hidden md:inline-flex h-8 rounded-md border border-[var(--border)] bg-[var(--surface)] overflow-hidden text-[11px] font-medium"
        >
          <button
            type="button"
            onClick={() => setMode('hybrid')}
            aria-pressed={state.mode === 'hybrid'}
            className={`px-2.5 transition-colors cursor-pointer ${
              state.mode === 'hybrid'
                ? 'bg-[var(--surface-subtle)] text-[var(--fg)]'
                : 'text-[var(--fg-subtle)] hover:text-[var(--fg-muted)]'
            }`}
          >
            Hybrid
          </button>
          <button
            type="button"
            onClick={() => setMode('bm25_only')}
            aria-pressed={state.mode === 'bm25_only'}
            className={`px-2.5 border-l border-[var(--border)] transition-colors cursor-pointer ${
              state.mode === 'bm25_only'
                ? 'bg-[var(--surface-subtle)] text-[var(--fg)]'
                : 'text-[var(--fg-subtle)] hover:text-[var(--fg-muted)]'
            }`}
          >
            BM25
          </button>
        </div>

        <button
          type="button"
          onClick={() => setAbstentionGate(!state.abstentionGate)}
          aria-pressed={state.abstentionGate}
          title="Require cause-grade evidence before asserting a root cause"
          className={`hidden md:inline-flex h-8 px-2.5 items-center gap-1.5 rounded-md border text-[11px] font-medium transition-colors cursor-pointer ${
            state.abstentionGate
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent)]'
              : 'border-[var(--border)] bg-[var(--surface)] text-[var(--fg-subtle)]'
          }`}
        >
          <ShieldCheck className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
          <span>Gate</span>
        </button>

        <button
          type="button"
          onClick={() => void runAnalysis()}
          disabled={!canAnalyze}
          className="h-8 px-3.5 inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-white text-xs font-medium disabled:opacity-45 disabled:cursor-not-allowed active:scale-[0.98] transition-all cursor-pointer"
        >
          <Play className="w-3 h-3" weight="fill" aria-hidden="true" />
          <span>{state.analyzing ? 'Diagnosing…' : 'Diagnose'}</span>
        </button>
      </div>
    </header>
  )
}
