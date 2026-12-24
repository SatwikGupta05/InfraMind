import { useEffect, useState } from 'react'
import { Check, Copy, MagnifyingGlass } from '@phosphor-icons/react'
import { fetchStageLogs } from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import { useDebounce } from '../hooks/useDebounce'
import type { LogsResponse } from '../types/inframind'
import { LogSkeleton } from './Skeletons'

type LevelFilter = 'ALL' | 'ERROR' | 'WARN'

export function LogViewer() {
  const { state, focusStage } = useWorkspace()
  const [query, setQuery] = useState('')
  const [level, setLevel] = useState<LevelFilter>('ALL')
  const [copied, setCopied] = useState(false)
  const debouncedQuery = useDebounce(query, 220)
  const [logs, setLogs] = useState<LogsResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const runId = state.selectedRunId
  const stageName = state.activeStage

  useEffect(() => {
    setQuery('')
    setLevel('ALL')
  }, [runId, stageName])

  useEffect(() => {
    if (!runId || !stageName) return
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    fetchStageLogs(runId, stageName, {
      q: debouncedQuery || undefined,
      signal: controller.signal,
    })
      .then((res) => {
        setLogs(res)
        setLoading(false)
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof Error ? err.message : 'Failed to load logs.')
        setLoading(false)
      })
    return () => controller.abort()
  }, [runId, stageName, debouncedQuery])

  const visibleLines = (logs?.lines ?? []).filter((line) =>
    level === 'ALL' ? true : line.level === level,
  )

  const handleCopy = async () => {
    const text = visibleLines.map((l) => `${l.line_no} ${l.level} ${l.message}`).join('\n')
    await navigator.clipboard.writeText(text)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1600)
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {(state.runDetail?.stages ?? []).map((stage) => (
            <button
              key={stage.name}
              type="button"
              onClick={() => focusStage(stage.name)}
              className={`h-7 px-2.5 rounded-md text-xs font-mono border transition-colors cursor-pointer ${
                stageName === stage.name
                  ? 'border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]'
                  : 'border-[var(--border)] bg-[var(--surface)] text-[var(--fg-muted)] hover:text-[var(--fg)]'
              }`}
            >
              {stage.name}
              {stage.log_errors > 0 && (
                <span className="ml-1.5 text-[var(--fail)]">{stage.log_errors}E</span>
              )}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-md border border-[var(--border)] bg-[var(--surface)] overflow-hidden text-[11px] font-mono">
            {(['ALL', 'ERROR', 'WARN'] as LevelFilter[]).map((lv) => (
              <button
                key={lv}
                type="button"
                onClick={() => setLevel(lv)}
                className={`h-7 px-2.5 border-l first:border-l-0 border-[var(--border)] cursor-pointer transition-colors ${
                  level === lv
                    ? 'bg-[var(--surface-subtle)] text-[var(--fg)]'
                    : 'text-[var(--fg-subtle)] hover:text-[var(--fg-muted)]'
                }`}
              >
                {lv}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => void handleCopy()}
            disabled={visibleLines.length === 0}
            className="h-7 px-2.5 inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] text-[11px] font-medium disabled:opacity-40 cursor-pointer"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-[var(--ok)]" /> : <Copy className="w-3.5 h-3.5" />}
            <span>{copied ? 'Copied' : 'Copy'}</span>
          </button>
        </div>
      </div>

      <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
        <div className="px-4 py-2 border-b border-[var(--border)] flex items-center gap-2.5">
          <MagnifyingGlass className="w-4 h-4 text-[var(--fg-subtle)] shrink-0" aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter log lines (e.g. MemoryError, 401, exit code 137)…"
            className="w-full bg-transparent text-xs font-mono outline-none placeholder:text-[var(--fg-subtle)]"
          />
          {logs?.log_file && (
            <span className="hidden sm:inline text-[11px] font-mono text-[var(--fg-subtle)] shrink-0">
              {logs.log_file}
            </span>
          )}
        </div>

        <div className="max-h-[560px] overflow-auto panel-scroll bg-[var(--bg)]">
          {loading ? (
            <LogSkeleton />
          ) : error ? (
            <p className="p-5 text-xs text-[var(--fail)]">{error}</p>
          ) : visibleLines.length === 0 ? (
            <p className="p-6 text-xs font-mono text-[var(--fg-subtle)]">
              No log lines match the current filter.
            </p>
          ) : (
            <div className="py-3 font-mono text-[12px] leading-6">
              {visibleLines.map((line) => {
                const levelColor =
                  line.level === 'ERROR'
                    ? 'text-[var(--fail)]'
                    : line.level === 'WARN'
                      ? 'text-[var(--warn)]'
                      : 'text-[var(--fg-subtle)]'
                return (
                  <div
                    key={line.line_no}
                    className={`px-4 flex gap-4 hover:bg-[var(--surface-subtle)]/70 ${
                      line.level === 'ERROR' ? 'bg-[var(--fail-soft)]/35' : ''
                    }`}
                  >
                    <span className="w-9 shrink-0 text-right select-none text-[var(--fg-subtle)] tabular-nums">
                      {line.line_no}
                    </span>
                    <span className={`w-12 shrink-0 select-none ${levelColor}`}>{line.level}</span>
                    <span className="whitespace-pre-wrap break-all text-[var(--fg)]">
                      {line.message}
                    </span>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
