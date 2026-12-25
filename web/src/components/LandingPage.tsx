import { useRef } from 'react'
import { motion, useScroll, useTransform } from 'framer-motion'
import {
  ArrowRight,
  CheckCircle,
  FileText,
  GitDiff,
  LockKey,
  Moon,
  ShieldCheck,
  Sun,
  TerminalWindow,
  WarningOctagon,
  XCircle,
} from '@phosphor-icons/react'
import { useWorkspace } from '../context/WorkspaceContext'

const EASE = [0.22, 1, 0.36, 1] as const

const STEPS = [
  {
    num: '01',
    title: 'Parse Run Bundle',
    desc: 'Reads run.json, metrics.csv, and per-stage logs into a validated DAG table.',
  },
  {
    num: '02',
    title: 'First Failure & Diff',
    desc: 'Deterministic code isolates the first failed/stalled stage and diffs it against baseline.',
  },
  {
    num: '03',
    title: 'Redact & Chunk',
    desc: 'Tokens, URL credentials, keys, and PEM blocks become [REDACTED] before anything leaves.',
  },
  {
    num: '04',
    title: 'Hybrid Retrieval',
    desc: 'BM25 exact-identifier search fused with dense embeddings via Reciprocal Rank Fusion.',
  },
  {
    num: '05',
    title: 'Cited Verdict + Gate',
    desc: 'Every claim must cite shown evidence. Without cause-grade proof, InfraMind abstains.',
  },
]

const EVAL_METRICS = [
  { value: '8', label: 'Eval scenarios', sub: '7 synthetic + 1 real CI' },
  { value: '100%', label: 'Stage accuracy', sub: 'deterministic by design' },
  { value: '100%', label: 'Citation precision', sub: 'closed-world resolution' },
  { value: '0%', label: 'False confidence', sub: 'live eval with gate on' },
]

export function LandingPage({
  onEnterWorkbench,
  onExploreSample,
}: {
  onEnterWorkbench: () => void
  onExploreSample: () => void
}) {
  const { state, toggleTheme } = useWorkspace()
  const heroRef = useRef<HTMLElement>(null)
  const { scrollYProgress } = useScroll({
    target: heroRef,
    offset: ['start start', 'end start'],
  })
  const previewY = useTransform(scrollYProgress, [0, 1], [0, 56])
  const previewScale = useTransform(scrollYProgress, [0, 1], [1, 0.96])

  return (
    <div className="min-h-[100svh] bg-[var(--bg)] text-[var(--fg)] relative">
      <div className="fixed inset-0 pointer-events-none grid-backdrop opacity-45" aria-hidden="true" />

      {/* Minimal Sticky Navigation */}
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--bg)]/85 backdrop-blur-md">
        <div className="max-w-[1280px] mx-auto px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <span className="w-8 h-8 rounded-lg bg-[var(--accent)] text-[#ffffe3] inline-flex items-center justify-center shrink-0">
              <TerminalWindow className="w-4.5 h-4.5" weight="bold" aria-hidden="true" />
            </span>
            <span className="text-[24px] font-bold tracking-[-0.035em] leading-none text-[var(--fg)]">
              InfraMind
            </span>
          </div>

          <nav className="hidden md:flex items-center gap-7 text-[13px] text-[var(--fg-muted)]">
            <a href="#why" className="hover:text-[var(--fg)] transition-colors">
              Why it helps
            </a>
            <a href="#how" className="hover:text-[var(--fg)] transition-colors">
              How it works
            </a>
            <a href="#trust" className="hover:text-[var(--fg)] transition-colors">
              Trust guarantees
            </a>
            <a href="#evals" className="hover:text-[var(--fg)] transition-colors">
              Benchmarks
            </a>
          </nav>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${state.theme === 'dark' ? 'light' : 'dark'} theme`}
              className="h-9 w-9 inline-flex items-center justify-center rounded-md border border-[var(--border)] bg-[var(--surface)] text-[var(--fg-muted)] hover:text-[var(--fg)] transition-colors cursor-pointer active:scale-[0.98]"
            >
              {state.theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            <button
              type="button"
              onClick={onEnterWorkbench}
              className="h-9 px-4 inline-flex items-center gap-2 rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-[#ffffe3] text-[13px] font-medium transition-all cursor-pointer active:scale-[0.98]"
            >
              <span>Open Workbench</span>
              <ArrowRight className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
            </button>
          </div>
        </div>
      </header>

      <main className="relative z-10">
        {/* Asymmetric Split Hero */}
        <section
          ref={heroRef}
          className="max-w-[1280px] mx-auto px-6 pt-16 pb-20 lg:pt-24 lg:pb-28 grid grid-cols-1 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] gap-12 lg:gap-16 items-center min-h-[calc(100svh-64px)]"
        >
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.65, ease: EASE }}
            className="space-y-6"
          >
            <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full border border-[var(--border-strong)] bg-[var(--surface)] text-[11px] font-mono text-[var(--fg-muted)]">
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--ok)]" aria-hidden="true" />
              <span>Deterministic root-cause forensics for CI &amp; data pipelines</span>
            </div>

            <h1 className="text-5xl sm:text-6xl lg:text-[4.25rem] font-bold tracking-[-0.04em] leading-[1.02] text-[var(--fg)]">
              InfraMind
            </h1>

            <h2 className="text-2xl sm:text-3xl font-semibold tracking-[-0.03em] leading-[1.18] text-[var(--fg-muted)] max-w-[26ch]">
              Know where your pipeline broke — and why.
            </h2>

            <p className="text-base sm:text-[17px] text-[var(--fg-muted)] leading-relaxed max-w-[54ch]">
              InfraMind isolates the first failing stage deterministically, diffs it against a
              known-good baseline, and explains the exact issue with clickable log citations —
              or tells you plainly when evidence is missing.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                onClick={onEnterWorkbench}
                className="h-11 px-6 inline-flex items-center gap-2 rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-white text-sm font-medium transition-all cursor-pointer active:scale-[0.98]"
              >
                <span>Get started</span>
                <ArrowRight className="w-4 h-4" weight="bold" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={onExploreSample}
                className="h-11 px-5 inline-flex items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] text-sm font-medium text-[var(--fg)] transition-all cursor-pointer active:scale-[0.98]"
              >
                <span>Inspect sample OOM failure</span>
              </button>
            </div>

            <div className="pt-4 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs font-mono text-[var(--fg-subtle)]">
              <span>No Docker required</span>
              <span>Upload your own .zip or logs</span>
              <span>Works offline (BM25)</span>
            </div>
          </motion.div>

          {/* Architectural Live Diagnosis Preview */}
          <motion.div
            style={{ y: previewY, scale: previewScale }}
            initial={{ opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.75, delay: 0.12, ease: EASE }}
            className="refract-panel rounded-xl overflow-hidden"
          >
            <div className="px-4 py-3 border-b border-[var(--border)] flex items-center justify-between text-[11px] font-mono text-[var(--fg-subtle)]">
              <span>sample report · oom_run vs good_run</span>
              <span className="text-[var(--fail)] inline-flex items-center gap-1">
                <XCircle className="w-3.5 h-3.5" weight="bold" aria-hidden="true" />
                transform failed
              </span>
            </div>

            <div className="p-5 space-y-5">
              {/* Stage rail */}
              <div className="flex items-center gap-1.5 text-[11px] font-mono overflow-x-auto">
                <span className="px-2 py-1 rounded bg-[var(--ok-soft)] text-[var(--ok)]">ingest</span>
                <span className="text-[var(--fg-subtle)]">→</span>
                <span className="px-2 py-1 rounded bg-[var(--ok-soft)] text-[var(--ok)]">validate</span>
                <span className="text-[var(--fg-subtle)]">→</span>
                <span className="px-2 py-1 rounded border border-[var(--fail-border)] bg-[var(--fail-soft)] text-[var(--fail)] font-medium">
                  transform
                </span>
                <span className="text-[var(--fg-subtle)]">→</span>
                <span className="px-2 py-1 rounded bg-[var(--surface-subtle)] text-[var(--fg-subtle)]">
                  load
                </span>
              </div>

              {/* Verdict */}
              <div className="border-l-2 border-[var(--fail)] pl-4 space-y-1.5">
                <div className="text-[10px] font-mono uppercase tracking-wider text-[var(--fail)]">
                  Suspected cause
                </div>
                <p className="text-[14px] font-medium leading-snug text-[var(--fg)]">
                  Transform ran out of memory and was killed by the kernel OOM killer (exit code
                  137) during a 2.10 GiB allocation.
                </p>
                <div className="pt-1 flex flex-wrap gap-1.5">
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-[var(--border)] bg-[var(--surface-subtle)] text-[10px] font-mono text-[var(--fg-muted)]">
                    <GitDiff className="w-3 h-3" aria-hidden="true" />
                    diff:transform:metrics.mem_mb
                  </span>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[10px] font-mono text-[var(--accent)]">
                    <FileText className="w-3 h-3" aria-hidden="true" />
                    oom_run:transform:1-5
                  </span>
                </div>
              </div>

              {/* Real delta bars */}
              <div className="pt-3 border-t border-[var(--border)] space-y-2.5 text-[11px] font-mono">
                <div className="flex items-center justify-between text-[var(--fg-subtle)]">
                  <span>metrics.mem_mb</span>
                  <span className="text-[var(--fail)] tabular-nums">2,150.6 → 8,012.4 MB</span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-[var(--surface-subtle)] overflow-hidden">
                  <div className="h-full w-[88%] rounded-full bg-[var(--fail)]" />
                </div>
              </div>

              {/* Quoted log excerpt */}
              <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 font-mono text-[11px] leading-5 text-[var(--fg-muted)]">
                <div>
                  <span className="text-[var(--fg-subtle)] mr-2.5">4</span>
                  <span className="text-[var(--fail)] mr-2">ERROR</span>
                  <span>MemoryError: unable to allocate 2.10 GiB</span>
                </div>
                <div className="bg-[var(--accent-soft)] -mx-3 px-3 border-l-2 border-[var(--accent)] text-[var(--fg)]">
                  <span className="text-[var(--fg-subtle)] mr-2.5">5</span>
                  <span className="text-[var(--fail)] mr-2">ERROR</span>
                  <span>process killed by the kernel OOM killer: exit code 137</span>
                </div>
              </div>
            </div>
          </motion.div>
        </section>

        {/* Why InfraMind Helps (Asymmetric 2-col contrast) */}
        <section id="why" className="max-w-[1280px] mx-auto px-6 py-24 border-t border-[var(--border)]">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.2 }}
            transition={{ duration: 0.6, ease: EASE }}
            className="grid grid-cols-1 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] gap-12 items-start"
          >
            <div className="space-y-3">
              <p className="text-[11px] font-mono uppercase tracking-widest text-[var(--accent)]">
                Why it matters
              </p>
              <h2 className="text-3xl font-semibold tracking-[-0.03em] leading-tight">
                Stop grepping 10,000 lines after every broken run.
              </h2>
              <p className="text-sm text-[var(--fg-muted)] leading-relaxed max-w-[46ch]">
                Complex pipelines fail quietly in one stage and cascade errors across five more.
                InfraMind separates hard facts from LLM prose so you reach the real cause in
                seconds.
              </p>
            </div>

            <div className="divide-y divide-[var(--border)] border-t border-b border-[var(--border)]">
              <div className="py-6 grid grid-cols-1 sm:grid-cols-2 gap-6">
                <div className="space-y-1.5">
                  <div className="text-xs font-mono text-[var(--fg-subtle)]">Without InfraMind</div>
                  <p className="text-sm text-[var(--fg-muted)] leading-relaxed">
                    Scroll through downstream skipped stages, compare configs by eye, and guess
                    which warning actually triggered the crash.
                  </p>
                </div>
                <div className="space-y-1.5">
                  <div className="text-xs font-mono text-[var(--ok)]">With InfraMind</div>
                  <p className="text-sm text-[var(--fg)] leading-relaxed">
                    Immediate first-failure isolation, ranked baseline diffs, and a single concise
                    verdict where every claim jumps straight to the cited line.
                  </p>
                </div>
              </div>

              <div className="py-6 grid grid-cols-1 sm:grid-cols-2 gap-6">
                <div className="space-y-1.5">
                  <div className="text-xs font-mono text-[var(--fg-subtle)]">Demo or real data</div>
                  <p className="text-sm text-[var(--fg-muted)] leading-relaxed">
                    Explore 7 controlled failure scenarios plus a real GitHub Actions CI failure
                    built right in — or drop in your own `.zip` run bundle.
                  </p>
                </div>
                <div className="space-y-1.5">
                  <div className="text-xs font-mono text-[var(--accent)]">Honest when unsure</div>
                  <p className="text-sm text-[var(--fg)] leading-relaxed">
                    When logs lack a concrete error signal, InfraMind refuses to hallucinate and
                    returns <span className="font-mono text-xs">insufficient_evidence</span> with
                    what data to collect next.
                  </p>
                </div>
              </div>
            </div>
          </motion.div>
        </section>

        {/* How It Works (5-step horizontal track) */}
        <section id="how" className="max-w-[1280px] mx-auto px-6 py-24 border-t border-[var(--border)]">
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.2 }}
            transition={{ duration: 0.55, ease: EASE }}
            className="max-w-xl mb-12 space-y-2.5"
          >
            <p className="text-[11px] font-mono uppercase tracking-widest text-[var(--accent)]">
              Architecture
            </p>
            <h2 className="text-3xl font-semibold tracking-[-0.03em] leading-tight">
              Deterministic backbone. Grounded explanation.
            </h2>
          </motion.div>

          <div className="grid grid-cols-1 md:grid-cols-5 border-t border-[var(--border)]">
            {STEPS.map((step, i) => (
              <motion.div
                key={step.num}
                initial={{ opacity: 0, y: 20 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.2 }}
                transition={{ duration: 0.5, delay: i * 0.06, ease: EASE }}
                className="py-6 md:pr-6 md:border-r last:border-r-0 md:pl-5 first:pl-0 border-b md:border-b-0 border-[var(--border)] space-y-2.5"
              >
                <span className="text-xs font-mono text-[var(--accent)] tabular-nums">
                  {step.num}
                </span>
                <h3 className="text-[15px] font-semibold tracking-tight text-[var(--fg)]">
                  {step.title}
                </h3>
                <p className="text-[13px] text-[var(--fg-muted)] leading-relaxed">{step.desc}</p>
              </motion.div>
            ))}
          </div>
        </section>

        {/* Trust Guarantees (Asymmetric Bento 70/30 + 50/50) */}
        <section id="trust" className="max-w-[1280px] mx-auto px-6 py-24 border-t border-[var(--border)]">
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.2 }}
            transition={{ duration: 0.55, ease: EASE }}
            className="max-w-xl mb-12 space-y-2.5"
          >
            <p className="text-[11px] font-mono uppercase tracking-widest text-[var(--accent)]">
              Trust guarantees
            </p>
            <h2 className="text-3xl font-semibold tracking-[-0.03em] leading-tight">
              Built so you can verify every claim.
            </h2>
          </motion.div>

          <div className="space-y-4">
            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,7fr)_minmax(0,3fr)] gap-4">
              <motion.div
                initial={{ opacity: 0, y: 18 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.2 }}
                transition={{ duration: 0.5, ease: EASE }}
                className="p-7 rounded-xl border border-[var(--border)] bg-[var(--surface)] space-y-3"
              >
                <CheckCircle className="w-5 h-5 text-[var(--accent)]" weight="duotone" aria-hidden="true" />
                <h3 className="text-lg font-semibold tracking-tight">Closed-world citations</h3>
                <p className="text-sm text-[var(--fg-muted)] leading-relaxed max-w-[58ch]">
                  The model can only cite IDs shown in its prompt. Every answer is strictly
                  validated and retried on unknown IDs or mismatched failure points — and in the
                  workbench, clicking any chip jumps straight to that exact redacted log line or
                  baseline diff.
                </p>
              </motion.div>

              <motion.div
                initial={{ opacity: 0, y: 18 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.2 }}
                transition={{ duration: 0.5, delay: 0.08, ease: EASE }}
                className="p-7 rounded-xl border border-[var(--border)] bg-[var(--surface)] space-y-3"
              >
                <WarningOctagon className="w-5 h-5 text-[var(--warn)]" weight="duotone" aria-hidden="true" />
                <h3 className="text-lg font-semibold tracking-tight">Abstention gate</h3>
                <p className="text-sm text-[var(--fg-muted)] leading-relaxed">
                  No cause-grade evidence? The verdict is forced to{' '}
                  <span className="font-mono text-xs text-[var(--fg)]">insufficient_evidence</span>{' '}
                  with <span className="font-mono text-xs">suspected_cause = null</span>.
                </p>
              </motion.div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <motion.div
                initial={{ opacity: 0, y: 18 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.2 }}
                transition={{ duration: 0.5, delay: 0.1, ease: EASE }}
                className="p-7 rounded-xl border border-[var(--border)] bg-[var(--surface)] space-y-3"
              >
                <LockKey className="w-5 h-5 text-[var(--ok)]" weight="duotone" aria-hidden="true" />
                <h3 className="text-lg font-semibold tracking-tight">Secret redaction</h3>
                <p className="text-sm text-[var(--fg-muted)] leading-relaxed">
                  API tokens, URL passwords, Authorization headers, PEM blocks, and secret config
                  keys are scrubbed to <span className="font-mono text-xs">[REDACTED]</span> before
                  embedding, prompting, or rendering over HTTP.
                </p>
              </motion.div>

              <motion.div
                initial={{ opacity: 0, y: 18 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.2 }}
                transition={{ duration: 0.5, delay: 0.14, ease: EASE }}
                className="p-7 rounded-xl border border-[var(--border)] bg-[var(--surface)] space-y-3"
              >
                <ShieldCheck className="w-5 h-5 text-[var(--accent)]" weight="duotone" aria-hidden="true" />
                <h3 className="text-lg font-semibold tracking-tight">Prompt-injection hardened</h3>
                <p className="text-sm text-[var(--fg-muted)] leading-relaxed">
                  Log text is labeled untrusted data. Injected instructions cannot override the
                  deterministic failure stage and never count as cause-grade evidence.
                </p>
              </motion.div>
            </div>
          </div>
        </section>

        {/* Verified Evaluation Snapshot */}
        <section id="evals" className="max-w-[1280px] mx-auto px-6 py-24 border-t border-[var(--border)]">
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.2 }}
            transition={{ duration: 0.55, ease: EASE }}
            className="grid grid-cols-2 lg:grid-cols-4 gap-8 py-4"
          >
            {EVAL_METRICS.map((m) => (
              <div key={m.label} className="space-y-1">
                <div className="text-4xl font-semibold font-mono tracking-tight tabular-nums text-[var(--fg)]">
                  {m.value}
                </div>
                <div className="text-sm font-medium text-[var(--fg)]">{m.label}</div>
                <div className="text-xs font-mono text-[var(--fg-subtle)]">{m.sub}</div>
              </div>
            ))}
          </motion.div>
          <p className="mt-6 text-xs text-[var(--fg-subtle)] max-w-[70ch] leading-relaxed">
            Measured on the committed eval harness (<span className="font-mono">evals/results/summary.md</span>).
            Because the synthetic scenarios were authored alongside the tool, these numbers measure
            citation discipline, deterministic routing, and abstention behavior — not general
            intelligence on arbitrary pipelines. 256 offline pytest checks pass locally.
          </p>
        </section>

        {/* Final CTA */}
        <section className="max-w-[1280px] mx-auto px-6 py-24 border-t border-[var(--border)]">
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.2 }}
            transition={{ duration: 0.55, ease: EASE }}
            className="flex flex-col md:flex-row md:items-end justify-between gap-6"
          >
            <div className="space-y-2.5 max-w-xl">
              <h2 className="text-3xl sm:text-4xl font-semibold tracking-[-0.03em] leading-tight">
                Ready to trace a failure?
              </h2>
              <p className="text-sm sm:text-base text-[var(--fg-muted)] leading-relaxed">
                Pick one of the built-in failing pipelines or upload your own run bundle to see
                the deterministic timeline, diffs, and cited diagnosis in action.
              </p>
            </div>
            <button
              type="button"
              onClick={onEnterWorkbench}
              className="h-12 px-7 shrink-0 inline-flex items-center gap-2.5 rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-white text-sm font-medium transition-all cursor-pointer active:scale-[0.98]"
            >
              <span>Launch InfraMind</span>
              <ArrowRight className="w-4 h-4" weight="bold" aria-hidden="true" />
            </button>
          </motion.div>
        </section>
      </main>

      <footer className="relative z-10 border-t border-[var(--border)]">
        <div className="max-w-[1280px] mx-auto px-6 py-6 flex flex-wrap items-center justify-between gap-3 text-xs font-mono text-[var(--fg-subtle)]">
          <span>InfraMind · local pipeline failure diagnostics</span>
          <span>FastAPI + React + Gemini + BM25 RRF</span>
        </div>
      </footer>
    </div>
  )
}
