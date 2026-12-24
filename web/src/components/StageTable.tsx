import { useWorkspace } from '../context/WorkspaceContext'
import { StageBadge } from './StageBadge'

function fmtNum(val: number | null, suffix = ''): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—'
  return `${val}${suffix}`
}

export function StageTable() {
  const { state, focusStage } = useWorkspace()
  const stages = state.runDetail?.stages ?? []

  if (stages.length === 0) {
    return <p className="text-sm text-[var(--fg-subtle)] py-6">No stages found in this bundle.</p>
  }

  return (
    <div className="overflow-x-auto panel-scroll">
      <table className="w-full text-left border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-[var(--border)] text-[10px] font-mono uppercase tracking-wider text-[var(--fg-subtle)]">
            <th className="py-2.5 pr-4 font-medium">Stage</th>
            <th className="py-2.5 px-3 font-medium">Status</th>
            <th className="py-2.5 px-3 font-medium">Duration</th>
            <th className="py-2.5 px-3 font-medium">Tool version</th>
            <th className="py-2.5 px-3 font-medium text-right">Mem MB</th>
            <th className="py-2.5 px-3 font-medium text-right">CPU %</th>
            <th className="py-2.5 px-3 font-medium text-right">Rows</th>
            <th className="py-2.5 pl-3 font-medium text-right">Logs</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[var(--border)]">
          {stages.map((stage) => {
            const active = state.activeStage === stage.name
            return (
              <tr
                key={stage.name}
                onClick={() => focusStage(stage.name, true)}
                className={`cursor-pointer transition-colors ${
                  active ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--surface-subtle)]/70'
                }`}
              >
                <td className="py-3 pr-4 font-mono font-medium text-[var(--fg)] whitespace-nowrap">
                  {stage.name}
                </td>
                <td className="py-3 px-3 whitespace-nowrap">
                  <StageBadge status={stage.effective_status} compact />
                </td>
                <td className="py-3 px-3 font-mono tabular-nums text-[var(--fg-muted)] whitespace-nowrap">
                  {fmtNum(stage.duration_s, 's')}
                </td>
                <td className="py-3 px-3 font-mono text-[var(--fg-muted)] whitespace-nowrap">
                  {stage.tool_version ?? '—'}
                </td>
                <td className="py-3 px-3 font-mono tabular-nums text-right text-[var(--fg-muted)]">
                  {fmtNum(stage.mem_mb)}
                </td>
                <td className="py-3 px-3 font-mono tabular-nums text-right text-[var(--fg-muted)]">
                  {fmtNum(stage.cpu_pct)}
                </td>
                <td className="py-3 px-3 font-mono tabular-nums text-right text-[var(--fg-muted)]">
                  {fmtNum(stage.rows)}
                </td>
                <td className="py-3 pl-3 font-mono tabular-nums text-right whitespace-nowrap">
                  <span className="text-[var(--fg-muted)]">{stage.log_lines}</span>
                  {stage.log_errors > 0 && (
                    <span className="ml-1.5 text-[var(--fail)]">{stage.log_errors}E</span>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
