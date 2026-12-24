import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { X } from '@phosphor-icons/react'
import { fetchStageLogs } from '../api/client'
import { useWorkspace, type DrawerTab } from '../context/WorkspaceContext'
import type { LogsResponse } from '../types/inframind'
import { LogSkeleton } from './Skeletons'
import { Tab, TabList, TabPanel, Tabs } from './Tabs'

export function EvidenceDrawer() {
  const { state, closeEvidence, setDrawerTab } = useWorkspace()
  const [logs, setLogs] = useState<LogsResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const firstHighlightRef = useRef<HTMLDivElement>(null)

  const citation = state.activeCitation
  const runId = state.selectedRunId
  const stage = citation?.stage || state.activeStage

  useEffect(() => {
    if (!state.evidenceOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeEvidence()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [state.evidenceOpen, closeEvidence])

  useEffect(() => {
    if (!state.evidenceOpen || state.drawerTab !== 'log' || !runId || !stage || stage === 'run') {
      return
    }
    const controller = new AbortController()
    setLoading(true)
    fetchStageLogs(runId, stage, { signal: controller.signal })
      .then((res) => {
        setLogs(res)
        setLoading(false)
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setLoading(false)
      })
    return () => controller.abort()
  }, [state.evidenceOpen, state.drawerTab, runId, stage])

  useEffect(() => {
    if (state.evidenceOpen && state.drawerTab === 'log') {
      window.setTimeout(() => {
        firstHighlightRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }, 120)
    }
  }, [logs, state.evidenceOpen, state.drawerTab, citation?.id])

  const highlightStart = citation?.kind === 'log' ? citation.lineStart : null
  const highlightEnd = citation?.kind === 'log' ? citation.lineEnd ?? highlightStart : null

  const matchingDiffs = (state.runDetail?.diffs ?? []).filter((d) =>
    citation?.kind === 'diff'
      ? d.id === citation.id || d.stage === citation.stage
      : !stage || d.stage === stage,
  )

  return (
    <AnimatePresence>
      {state.evidenceOpen && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.18 }}
          onClick={closeEvidence}
          className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[2px]"
        >
          <motion.aside
            role="dialog"
            aria-modal="true"
            aria-label="Citation evidence inspector"
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ type: 'spring', stiffness: 320, damping: 32 }}
            onClick={(e) => e.stopPropagation()}
            className="refract-panel w-full max-w-xl h-full flex flex-col border-l border-[var(--glass-border)]"
          >
            <div className="px-5 py-3.5 border-b border-[var(--border)] flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-[10px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
                  Evidence Inspector
                </div>
                <div className="text-xs font-mono font-medium text-[var(--fg)] truncate mt-0.5">
                  {citation?.id ?? stage ?? 'evidence'}
                </div>
              </div>
              <button
                type="button"
                onClick={closeEvidence}
                aria-label="Close evidence drawer"
                className="h-8 w-8 inline-flex items-center justify-center rounded-md hover:bg-[var(--surface-subtle)] text-[var(--fg-muted)] cursor-pointer shrink-0"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="px-5 pt-1">
              <Tabs
                value={state.drawerTab}
                onChange={(next) => setDrawerTab(next as DrawerTab)}
              >
                <TabList label="Inspector view">
                  <Tab id="log">Log context</Tab>
                  <Tab id="diff" badge={matchingDiffs.length}>
                    Diff
                  </Tab>
                </TabList>

                <TabPanel id="log" className="py-4">
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] max-h-[calc(100svh-170px)] overflow-auto panel-scroll">
                    {loading ? (
                      <LogSkeleton />
                    ) : !logs || logs.lines.length === 0 ? (
                      <p className="p-5 text-xs font-mono text-[var(--fg-subtle)]">
                        No log lines recorded for stage {stage}.
                      </p>
                    ) : (
                      <div className="py-3 font-mono text-[11.5px] leading-6">
                        {logs.lines.map((line) => {
                          const inRange =
                            highlightStart !== null &&
                            highlightEnd !== null &&
                            line.line_no >= highlightStart &&
                            line.line_no <= highlightEnd
                          const isFirst = inRange && line.line_no === highlightStart
                          const levelColor =
                            line.level === 'ERROR'
                              ? 'text-[var(--fail)]'
                              : line.level === 'WARN'
                                ? 'text-[var(--warn)]'
                                : 'text-[var(--fg-subtle)]'
                          return (
                            <div
                              key={line.line_no}
                              ref={isFirst ? firstHighlightRef : undefined}
                              className={`px-4 flex gap-3 border-l-2 ${
                                inRange
                                  ? 'bg-[var(--accent-soft)] border-[var(--accent)]'
                                  : 'border-transparent'
                              }`}
                            >
                              <span className="w-8 shrink-0 text-right select-none text-[var(--fg-subtle)] tabular-nums">
                                {line.line_no}
                              </span>
                              <span className={`w-11 shrink-0 select-none ${levelColor}`}>
                                {line.level}
                              </span>
                              <span className="whitespace-pre-wrap break-all text-[var(--fg)]">
                                {line.message}
                              </span>
                            </div>
                          )
                        })}
                      </div>
                    )}
                  </div>
                </TabPanel>

                <TabPanel id="diff" className="py-4 space-y-3 max-h-[calc(100svh-150px)] overflow-auto panel-scroll">
                  {matchingDiffs.length === 0 ? (
                    <p className="text-xs font-mono text-[var(--fg-subtle)]">
                      No matching baseline diff items.
                    </p>
                  ) : (
                    matchingDiffs.map((item) => {
                      const highlighted = citation?.id === item.id
                      return (
                        <div
                          key={item.id}
                          className={`p-3.5 rounded-lg border font-mono text-xs space-y-1.5 ${
                            highlighted
                              ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                              : 'border-[var(--border)] bg-[var(--bg)]'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-[var(--fg)]">
                              {item.stage} · {item.field}
                            </span>
                            <span className="text-[10px] uppercase text-[var(--fg-subtle)]">
                              {item.severity}
                            </span>
                          </div>
                          <div className="text-[11px] text-[var(--fg-muted)] break-all">
                            baseline: {JSON.stringify(item.baseline)}
                          </div>
                          <div className="text-[11px] text-[var(--fg)] break-all">
                            current: {JSON.stringify(item.current)}
                          </div>
                          {item.note && (
                            <div className="text-[10px] text-[var(--fg-subtle)] pt-0.5">
                              {item.note}
                            </div>
                          )}
                        </div>
                      )
                    })
                  )}
                </TabPanel>
              </Tabs>
            </div>
          </motion.aside>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
