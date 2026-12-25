import { createContext, useContext, useId, type KeyboardEvent, type ReactNode } from 'react'
import { motion } from 'framer-motion'

interface TabsContextValue {
  value: string
  onChange: (next: string) => void
  baseId: string
  layoutGroup: string
}

const TabsContext = createContext<TabsContextValue | undefined>(undefined)

function useTabsContext() {
  const ctx = useContext(TabsContext)
  if (!ctx) throw new Error('Tab components must be used inside <Tabs>')
  return ctx
}

export function Tabs({
  value,
  onChange,
  children,
  className = '',
}: {
  value: string
  onChange: (next: string) => void
  children: ReactNode
  className?: string
}) {
  const baseId = useId()
  return (
    <TabsContext.Provider value={{ value, onChange, baseId, layoutGroup: `tab-ind-${baseId}` }}>
      <div className={className}>{children}</div>
    </TabsContext.Provider>
  )
}

export function TabList({
  label,
  children,
  className = '',
}: {
  label: string
  children: ReactNode
  className?: string
}) {
  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const tabs = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'),
    )
    if (tabs.length === 0) return
    const currentIndex = tabs.indexOf(document.activeElement as HTMLButtonElement)
    if (currentIndex === -1) return
    if (event.key === 'ArrowRight') {
      event.preventDefault()
      const next = tabs[(currentIndex + 1) % tabs.length]
      next.focus()
      next.click()
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault()
      const prev = tabs[(currentIndex - 1 + tabs.length) % tabs.length]
      prev.focus()
      prev.click()
    }
  }

  return (
    <div
      role="tablist"
      aria-label={label}
      onKeyDown={handleKeyDown}
      className={`flex items-center gap-1 border-b border-[var(--border)] overflow-x-auto panel-scroll ${className}`}
    >
      {children}
    </div>
  )
}

export function Tab({
  id,
  children,
  badge,
}: {
  id: string
  children: ReactNode
  badge?: number | string
}) {
  const { value, onChange, baseId, layoutGroup } = useTabsContext()
  const active = value === id
  return (
    <button
      id={`${baseId}-tab-${id}`}
      type="button"
      role="tab"
      aria-selected={active}
      aria-controls={`${baseId}-panel-${id}`}
      tabIndex={active ? 0 : -1}
      onClick={() => onChange(id)}
      className={`relative px-3.5 py-2.5 text-[14px] font-medium whitespace-nowrap transition-colors cursor-pointer active:scale-[0.98] ${
        active
          ? 'text-[var(--fg)]'
          : 'text-[var(--fg-subtle)] hover:text-[var(--fg-muted)]'
      }`}
    >
      <span className="inline-flex items-center gap-1.5">
        {children}
        {badge !== undefined && (
          <span
            className={`font-mono text-[11px] px-1.5 py-0.5 rounded-full tabular-nums ${
              active
                ? 'bg-[var(--highlight-bg)] text-[var(--highlight-ink)] font-semibold'
                : 'bg-[var(--surface-subtle)] text-[var(--fg-subtle)]'
            }`}
          >
            {badge}
          </span>
        )}
      </span>
      {active && (
        <motion.span
          layoutId={layoutGroup}
          transition={{ type: 'spring', stiffness: 360, damping: 32 }}
          aria-hidden="true"
          className="absolute inset-x-1 -bottom-px h-[2px] rounded-full bg-[var(--accent-text)]"
        />
      )}
    </button>
  )
}

export function TabPanel({
  id,
  children,
  className = '',
}: {
  id: string
  children: ReactNode
  className?: string
}) {
  const { value, baseId } = useTabsContext()
  if (value !== id) return null
  return (
    <motion.div
      key={id}
      id={`${baseId}-panel-${id}`}
      role="tabpanel"
      aria-labelledby={`${baseId}-tab-${id}`}
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
      className={className}
    >
      {children}
    </motion.div>
  )
}
