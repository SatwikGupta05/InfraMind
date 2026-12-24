import { useWorkspace } from '../context/WorkspaceContext'

export function ConfigViewer() {
  const { state } = useWorkspace()
  const activeStage = state.runDetail?.stages.find((s) => s.name === state.activeStage) ?? null

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <section className="space-y-2">
        <h3 className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
          Run config (redacted)
        </h3>
        <pre className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] font-mono text-xs leading-relaxed overflow-x-auto panel-scroll text-[var(--fg)]">
          {JSON.stringify(state.runDetail?.config ?? {}, null, 2)}
        </pre>
      </section>

      <section className="space-y-2">
        <h3 className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
          Stage config · {activeStage?.name ?? 'none'} (redacted)
        </h3>
        <pre className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] font-mono text-xs leading-relaxed overflow-x-auto panel-scroll text-[var(--fg)]">
          {JSON.stringify(activeStage?.config ?? {}, null, 2)}
        </pre>
      </section>
    </div>
  )
}
