import { useEffect, useRef, useState, type FormEvent } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  ChatTeardropText,
  Lightbulb,
  PaperPlaneRight,
  ShieldWarning,
  Trash,
  X,
} from '@phosphor-icons/react'
import { ApiError, sendChatMessage } from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import type { ChatResponse, ChatTurn, Citation } from '../types/inframind'
import { CitationChip } from './CitationChip'

interface ThreadItem {
  id: string
  role: 'user' | 'assistant'
  content: string | null
  recommendation?: string | null
  unconfirmed?: string | null
  citations?: Citation[]
  insufficient?: boolean
  retrievedChunks?: number
  latencyMs?: number
  mode?: string
}

const STARTER_PROMPTS = [
  'Why did this run fail?',
  'What should I change to fix it?',
  'What changed vs baseline?',
  'Any warnings in earlier stages?',
]

function ChatBody({ onClose }: { onClose?: () => void }) {
  const { state, focusCitation } = useWorkspace()
  const [items, setItems] = useState<ThreadItem[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  const runId = state.selectedRunId
  const hasKey = state.health?.has_gemini_key ?? true

  useEffect(() => {
    setItems([])
    setError(null)
    setInput('')
  }, [runId, state.selectedBaselineId])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [items, sending])

  const submitQuestion = async (rawQuestion: string) => {
    const question = rawQuestion.trim()
    if (!question || !runId || sending) return
    setError(null)
    setInput('')

    const userMsg: ThreadItem = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: question,
    }
    const history: ChatTurn[] = items
      .slice(-8)
      .map((m) => ({
        role: m.role,
        content: [m.content, m.recommendation].filter(Boolean).join('\n'),
      }))
      .filter((m) => m.content.trim().length > 0)
    setItems((prev) => [...prev, userMsg])
    setSending(true)

    try {
      const res: ChatResponse = await sendChatMessage({
        run_id: runId,
        baseline_id: state.selectedBaselineId,
        message: question,
        history,
        mode: state.mode,
        k: 6,
      })
      setItems((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          content: res.answer,
          recommendation: res.recommendation,
          unconfirmed: res.unconfirmed,
          citations: res.citations,
          insufficient: res.insufficient_evidence,
          retrievedChunks: res.retrieved_chunks,
          latencyMs: res.latency_ms,
          mode: res.mode,
        },
      ])
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Failed to send message.',
      )
    } finally {
      setSending(false)
    }
  }

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault()
    void submitQuestion(input)
  }

  return (
    <div className="flex flex-col h-full bg-[var(--surface)]">
      {/* Header */}
      <div className="h-14 px-4 border-b border-[var(--border)] flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="w-7 h-7 rounded-md bg-[var(--highlight-bg)] text-[var(--highlight-ink)] border border-[var(--highlight-border)] inline-flex items-center justify-center shrink-0">
            <ChatTeardropText className="w-4 h-4" weight="bold" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <div className="text-[13.5px] font-semibold leading-tight text-[var(--fg)]">
              InfraMind Assistant
            </div>
            <div className="text-[11px] font-mono text-[var(--fg-subtle)] truncate leading-tight">
              {runId ?? 'no run'} · {state.mode}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          {items.length > 0 && (
            <button
              type="button"
              onClick={() => setItems([])}
              title="Clear conversation"
              aria-label="Clear conversation"
              className="h-7 w-7 inline-flex items-center justify-center rounded-md text-[var(--fg-subtle)] hover:text-[var(--fail)] hover:bg-[var(--surface-subtle)] cursor-pointer transition-colors"
            >
              <Trash className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          )}
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              title="Collapse assistant"
              aria-label="Close assistant panel"
              className="h-7 w-7 inline-flex items-center justify-center rounded-md text-[var(--fg-subtle)] hover:text-[var(--fg)] hover:bg-[var(--surface-subtle)] cursor-pointer transition-colors"
            >
              <X className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      {/* Scrollable thread */}
      <div className="flex-1 overflow-y-auto panel-scroll px-4 py-5 space-y-5">
        {!runId ? (
          <p className="text-xs text-[var(--fg-subtle)]">
            Select or upload a run bundle to start asking questions.
          </p>
        ) : items.length === 0 ? (
          <div className="space-y-4">
            <p className="text-[13px] text-[var(--fg-muted)] leading-relaxed">
              Ask follow-ups while reading the logs or diffs beside this pane. Facts cite shown
              lines; fix ideas appear separately as advice.
            </p>
            <div className="space-y-1.5">
              <div className="text-[10px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
                Suggested prompts
              </div>
              <div className="flex flex-col gap-1.5">
                {STARTER_PROMPTS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    disabled={!hasKey || sending}
                    onClick={() => void submitQuestion(q)}
                    className="w-full text-left px-3 py-2 rounded-lg bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] text-[12.5px] text-[var(--fg)] transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed active:scale-[0.99]"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          items.map((item) => (
            <motion.div
              key={item.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className={`flex ${item.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              {item.role === 'user' ? (
                <div className="max-w-[86%] px-3.5 py-2.5 rounded-xl rounded-br-sm bg-[var(--accent)] text-[#ffffe3] text-[13px] leading-relaxed">
                  {item.content}
                </div>
              ) : (
                <div className="w-full space-y-2.5 border-l-2 border-[var(--accent)] pl-3.5 py-0.5">
                  {item.insufficient && (
                    <div className="inline-flex items-center gap-1.5 text-[10.5px] font-mono text-[var(--warn)]">
                      <ShieldWarning className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
                      <span>Insufficient evidence</span>
                    </div>
                  )}
                  {item.content && (
                    <p className="text-[13px] leading-relaxed text-[var(--fg)] whitespace-pre-wrap">
                      {item.content}
                    </p>
                  )}
                  {item.recommendation && (
                    <div className="rounded-lg bg-[var(--olive-soft)] border border-[var(--olive-border)] px-3 py-2.5 space-y-1">
                      <div className="inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-wider text-[var(--olive)] font-medium">
                        <Lightbulb className="w-3 h-3" weight="bold" aria-hidden="true" />
                        <span>Recommendation</span>
                      </div>
                      <p className="text-[12.5px] leading-relaxed text-[var(--fg)] whitespace-pre-wrap">
                        {item.recommendation}
                      </p>
                    </div>
                  )}
                  {item.unconfirmed && (
                    <p className="text-[11.5px] leading-relaxed text-[var(--fg-subtle)]">
                      <span className="font-mono uppercase text-[9.5px] tracking-wider mr-1.5">
                        Not in logs:
                      </span>
                      {item.unconfirmed}
                    </p>
                  )}
                  {item.citations && item.citations.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-0.5">
                      {item.citations.map((cite) => (
                        <CitationChip
                          key={cite.id}
                          id={cite.id}
                          kind={cite.kind}
                          active={state.evidenceOpen && state.activeCitation?.id === cite.id}
                          onClick={() => focusCitation(cite.id, cite)}
                        />
                      ))}
                    </div>
                  )}
                  <div className="text-[10px] font-mono text-[var(--fg-subtle)] tabular-nums">
                    {item.retrievedChunks ?? 0} chunks · {item.mode ?? state.mode} ·{' '}
                    {Math.round(item.latencyMs ?? 0)} ms
                  </div>
                </div>
              )}
            </motion.div>
          ))
        )}

        {sending && (
          <div className="space-y-2 border-l-2 border-[var(--border-strong)] pl-3.5 py-1">
            <div className="skeleton h-3 w-3/4 rounded" />
            <div className="skeleton h-3 w-1/2 rounded" />
          </div>
        )}

        {error && (
          <p
            role="alert"
            className="text-xs text-[var(--fail)] bg-[var(--fail-soft)] border border-[var(--fail-border)] px-3 py-2 rounded-lg"
          >
            {error}
          </p>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Composer */}
      <form
        onSubmit={handleSubmit}
        className="p-3 border-t border-[var(--border)] bg-[var(--bg)]/60 shrink-0"
      >
        <div className="flex items-center gap-2 rounded-lg border border-[var(--border-strong)] bg-[var(--surface-elevated)] px-2.5 py-1.5 focus-within:border-[var(--accent)] transition-colors">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={!runId || !hasKey || sending}
            placeholder={
              hasKey ? 'Ask about logs, diffs, or fixes…' : 'Set GEMINI_API_KEY in .env'
            }
            className="flex-1 bg-transparent text-[13px] text-[var(--fg)] placeholder:text-[var(--fg-subtle)] outline-none min-w-0 disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={!runId || !hasKey || sending || !input.trim()}
            aria-label="Send message"
            className="h-8 w-8 inline-flex items-center justify-center rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-[#ffffe3] disabled:opacity-35 disabled:cursor-not-allowed active:scale-[0.95] transition-all cursor-pointer shrink-0"
          >
            <PaperPlaneRight className="w-3.5 h-3.5" weight="fill" aria-hidden="true" />
          </button>
        </div>
      </form>
    </div>
  )
}

export function ChatPanel() {
  const { state, setChatOpen } = useWorkspace()

  return (
    <>
      {/* Desktop docked right pane (xl+) */}
      <AnimatePresence initial={false}>
        {state.chatOpen && (
          <motion.aside
            aria-label="RAG assistant panel"
            initial={{ opacity: 0, x: 24 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 24 }}
            transition={{ type: 'spring', stiffness: 320, damping: 32 }}
            className="hidden xl:flex flex-col w-[368px] shrink-0 border-l border-[var(--border)] h-[100svh] sticky top-0"
          >
            <ChatBody onClose={() => setChatOpen(false)} />
          </motion.aside>
        )}
      </AnimatePresence>

      {/* Tablet / mobile slide-over (< xl) */}
      <AnimatePresence>
        {state.chatOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.16 }}
            onClick={() => setChatOpen(false)}
            className="fixed inset-0 z-40 xl:hidden flex justify-end bg-black/40 backdrop-blur-[2px]"
          >
            <motion.aside
              aria-label="RAG assistant panel"
              initial={{ x: '100%' }}
              animate={{ x: 0 }}
              exit={{ x: '100%' }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-md h-full border-l border-[var(--border-strong)] shadow-2xl"
            >
              <ChatBody onClose={() => setChatOpen(false)} />
            </motion.aside>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  )
}
