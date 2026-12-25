import { ChatTeardropText, List, Play, ShieldCheck } from '@phosphor-icons/react'
import { useWorkspace } from '../context/WorkspaceContext'

export function TopHeader() {
  const {
    state,
    selectBaseline,
    setMode,
    setAbstentionGate,
    runAnalysis,
    setChatOpen,
    setMobileMenuOpen,
  } = useWorkspace()

  const canAnalyze = Boolean(state.selectedRunId) && !state.loadingDetail && !state.analyzing

  return (
    <header className="sticky top-0 z-20 h-14 px-4 lg:px-7 border-b border-[var(--border)] bg-[var(--bg)]/88 backdrop-blur-md flex items-center justify-between gap-3">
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
          <span className="text-[15px] font-mono font-semibold text-[var(--fg)] truncate">
            {state.selectedRunId ?? 'Select a run'}
          </span>
          {state.runDetail?.pipeline && (
            <span
              title="Pipeline name from run.json"
              className="hidden sm:inline text-[12px] font-mono px-2 py-0.5 rounded bg-[var(--surface-subtle)] text-[var(--fg-muted)] truncate"
            >
              pipeline: {state.runDetail.pipeline}
            </span>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <label htmlFor="baseline-picker" className="hidden md:inline text-[12px] font-mono text-[var(--fg-subtle)]">
          vs
        </label>
        <select
          id="baseline-picker"
          aria-label="Baseline run"
          value={state.selectedBaselineId ?? ''}
          onChange={(e) => selectBaseline(e.target.value || null)}
          disabled={state.loadingRuns || state.runs.length === 0}
          className="hidden sm:block h-9 px-2.5 text-[13px] font-mono rounded-md border border-[var(--border)] bg-[var(--surface)] text-[var(--fg)] max-w-[160px]"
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
          className="hidden md:inline-flex h-9 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] overflow-hidden text-[12.5px] font-medium"
        >
          <button
            type="button"
            onClick={() => setMode('hybrid')}
            aria-pressed={state.mode === 'hybrid'}
            className={`px-3 transition-colors cursor-pointer ${
              state.mode === 'hybrid'
                ? 'bg-[var(--highlight-bg)] text-[var(--highlight-ink)] font-semibold'
                : 'text-[var(--fg-muted)] hover:text-[var(--fg)]'
            }`}
          >
            Hybrid
          </button>
          <button
            type="button"
            onClick={() => setMode('bm25_only')}
            aria-pressed={state.mode === 'bm25_only'}
            className={`px-3 border-l border-[var(--border)] transition-colors cursor-pointer ${
              state.mode === 'bm25_only'
                ? 'bg-[var(--highlight-bg)] text-[var(--highlight-ink)] font-semibold'
                : 'text-[var(--fg-muted)] hover:text-[var(--fg)]'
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
          className={`hidden md:inline-flex h-9 px-3 items-center gap-1.5 rounded-md border text-[12.5px] font-medium transition-colors cursor-pointer ${
            state.abstentionGate
              ? 'border-[var(--olive-border)] bg-[var(--olive-soft)] text-[var(--olive)]'
              : 'border-[var(--border)] bg-[var(--surface)] text-[var(--fg-subtle)]'
          }`}
        >
          <ShieldCheck className="w-4 h-4" weight="bold" aria-hidden="true" />
          <span>Gate</span>
        </button>

        <button
          type="button"
          onClick={() => setChatOpen(!state.chatOpen)}
          aria-pressed={state.chatOpen}
          className={`h-9 px-3.5 inline-flex items-center gap-1.5 rounded-md border text-[13px] font-semibold transition-all cursor-pointer active:scale-[0.98] ${
            state.chatOpen
              ? 'border-[var(--highlight-border)] bg-[var(--highlight-bg)] text-[var(--highlight-ink)]'
              : 'border-[var(--border-strong)] bg-[var(--surface)] text-[var(--fg)] hover:bg-[var(--surface-subtle)]'
          }`}
        >
          <ChatTeardropText className="w-4 h-4" weight="bold" aria-hidden="true" />
          <span className="hidden sm:inline">Ask AI</span>
        </button>

        <button
          type="button"
          onClick={() => void runAnalysis()}
          disabled={!canAnalyze}
          className="h-9 px-4 inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-[#ffffe3] text-[13px] font-semibold disabled:opacity-45 disabled:cursor-not-allowed active:scale-[0.98] transition-all cursor-pointer"
        >
          <Play className="w-3.5 h-3.5" weight="fill" aria-hidden="true" />
          <span>{state.analyzing ? 'Diagnosing…' : 'Diagnose'}</span>
        </button>
      </div>
    </header>
  )
}
