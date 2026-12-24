export function VerdictSkeleton() {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] gap-8 py-2">
      <div className="space-y-3">
        <div className="skeleton h-3.5 w-32 rounded" />
        <div className="skeleton h-8 w-4/5 rounded" />
        <div className="skeleton h-4 w-3/5 rounded" />
      </div>
      <div className="space-y-3">
        <div className="skeleton h-3 w-full rounded" />
        <div className="skeleton h-3 w-5/6 rounded" />
        <div className="skeleton h-3 w-2/3 rounded" />
      </div>
    </div>
  )
}

export function LogSkeleton() {
  return (
    <div className="p-5 space-y-2.5">
      {[82, 58, 94, 70, 50, 88, 66, 79].map((w, i) => (
        <div key={i} className="flex items-center gap-3">
          <div className="skeleton h-3 w-8 rounded shrink-0" />
          <div className="skeleton h-3 rounded" style={{ width: `${w}%` }} />
        </div>
      ))}
    </div>
  )
}
