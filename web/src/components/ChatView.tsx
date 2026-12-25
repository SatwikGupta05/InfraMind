import { useEffect, useRef, useState, type FormEvent } from 'react'
import { motion } from 'framer-motion'
import {
  ChatCircleText,
  PaperPlaneRight,
  ShieldWarning,
  Trash,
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
  'Why did this pipeline fail?',
  'What changed compared to the baseline?',
  'Which fault rules were ruled out and why?',
  'Were there any warnings in earlier stages?',
]

export function ChatView() {
  const { state, focusCitation } = useWorkspace()
  const [items, setItems] = useState<ThreadItem[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  const runId = state.selectedRunId
  const hasKey = state.health?.has_gemini_key ?? true

  // Reset conversation whenever the user switches to a different run.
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
      const assistantMsg: ThreadItem = {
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
      }
      setItems((prev) => [...prev, assistantMsg])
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

  if (!runId) {
    return (
      <p className="text-sm text-[var(--fg-subtle)] py-6">
        Select or upload a run bundle first to ask follow-up questions.
      </p>
    )
  }

  return (
    <div className="flex flex-col border border-[var(--border)] rounded-xl bg-[var(--surface)] overflow-hidden">
      {/* Header */}
      <div className="px-5 py-3 border-b border-[var(--border)] flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <ChatCircleText
            className="w-4 h-4 text-[var(--accent)] shrink-0"
            weight="duotone"
            aria-hidden="true"
          />
          <span className="text-xs font-mono font-medium text-[var(--fg)] truncate">
            RAG Chat · {runId}
          </span>
          <span className="hidden sm:inline text-[11px] font-mono text-[var(--fg-subtle)]">
            ({state.mode})
          </span>
        </div>
        {items.length > 0 && (
          <button
            type="button"
            onClick={() => setItems([])}
            className="h-7 px-2 inline-flex items-center gap-1 rounded text-[11px] font-mono text-[var(--fg-subtle)] hover:text-[var(--fail)] cursor-pointer"
          >
            <Trash className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Clear</span>
          </button>
        )}
      </div>

      {/* Thread */}
      <div className="p-5 space-y-5 min-h-[280px] max-h-[520px] overflow-y-auto panel-scroll bg-[var(--bg)]">
        {items.length === 0 ? (
          <div className="space-y-4 py-4">
            <div className="space-y-1.5 max-w-[56ch]">
              <h3 className="text-sm font-semibold text-[var(--fg)]">
                Ask about this run&apos;s logs, diffs, or ruled-out checks.
              </h3>
              <p className="text-xs text-[var(--fg-muted)] leading-relaxed">
                Every question runs retrieval over the redacted log chunks ({state.mode}) and
                returns grounded citations you can click to open the exact log line or diff.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {STARTER_PROMPTS.map((q) => (
                <button
                  key={q}
                  type="button"
                  disabled={!hasKey || sending}
                  onClick={() => void submitQuestion(q)}
                  className="px-3 py-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] hover:border-[var(--accent)] hover:text-[var(--accent)] text-xs text-[var(--fg-muted)] transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed active:scale-[0.98]"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        ) : (
          items.map((item) => (
            <motion.div
              key={item.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.22 }}
              className={`flex ${item.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              {item.role === 'user' ? (
                <div className="max-w-[82%] px-4 py-2.5 rounded-lg bg-[var(--accent)] text-[#fdfbd4] text-[13.5px] leading-relaxed">
                  {item.content}
                </div>
              ) : (
                <div className="max-w-[90%] space-y-2.5 border-l-2 border-[var(--accent)] pl-4 py-1">
                  {item.insufficient && (
                    <div className="inline-flex items-center gap-1.5 text-[11px] font-mono text-[var(--warn)]">
                      <ShieldWarning className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
                      <span>Insufficient evidence — refusing to guess</span>
                    </div>
                  )}
                  {item.content && (
                    <p className="text-[13.5px] leading-relaxed text-[var(--fg)] whitespace-pre-wrap">
                      {item.content}
                    </p>
                  )}
                  {item.recommendation && (
                    <div className="rounded-md border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3.5 py-2.5 space-y-1">
                      <div className="text-[10px] font-mono uppercase tracking-wider text-[var(--accent)]">
                        Recommendation (engineering advice)
                      </div>
                      <p className="text-[13px] leading-relaxed text-[var(--fg)] whitespace-pre-wrap">
                        {item.recommendation}
                      </p>
                    </div>
                  )}
                  {item.unconfirmed && (
                    <div className="text-[12px] leading-relaxed text-[var(--fg-muted)] border-l border-[var(--border-strong)] pl-3">
                      <span className="font-mono text-[10px] uppercase tracking-wider text-[var(--fg-subtle)] mr-1.5">
                        Not confirmed in logs:
                      </span>
                      {item.unconfirmed}
                    </div>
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
                    retrieved {item.retrievedChunks ?? 0} chunks · {item.mode ?? state.mode} ·{' '}
                    {Math.round(item.latencyMs ?? 0)} ms
                  </div>
                </div>
              )}
            </motion.div>
          ))
        )}

        {sending && (
          <div className="space-y-2 border-l-2 border-[var(--border-strong)] pl-4 py-1 max-w-md">
            <div className="skeleton h-3 w-48 rounded" />
            <div className="skeleton h-3 w-72 rounded" />
          </div>
        )}

        {error && (
          <p
            role="alert"
            className="text-xs text-[var(--fail)] bg-[var(--fail-soft)] border border-[var(--fail-border)] px-3.5 py-2.5 rounded-md"
          >
            {error}
          </p>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Input */}
      <form
        onSubmit={handleSubmit}
        className="px-4 py-3 border-t border-[var(--border)] flex items-center gap-2.5 bg-[var(--surface)]"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={!hasKey || sending}
          placeholder={
            hasKey
              ? 'Ask a follow-up question about this failure…'
              : 'GEMINI_API_KEY required to use the RAG chatbot'
          }
          className="flex-1 h-9 px-3 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] text-sm text-[var(--fg)] placeholder:text-[var(--fg-subtle)] disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={!hasKey || sending || !input.trim()}
          className="h-9 px-4 inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-white text-xs font-medium disabled:opacity-45 disabled:cursor-not-allowed active:scale-[0.98] transition-all cursor-pointer"
        >
          <PaperPlaneRight className="w-3.5 h-3.5" weight="fill" aria-hidden="true" />
          <span>{sending ? 'Sending…' : 'Ask'}</span>
        </button>
      </form>
    </div>
  )
}
