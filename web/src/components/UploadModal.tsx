import { useEffect, useRef, useState, type DragEvent } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { UploadSimple, X } from '@phosphor-icons/react'
import { ApiError, uploadBundle } from '../api/client'
import type { RunSummary } from '../types/inframind'

const MAX_BYTES = 25 * 1024 * 1024

export function UploadModal({
  open,
  onClose,
  onUploaded,
}: {
  open: boolean
  onClose: () => void
  onUploaded: (run: RunSummary) => void
}) {
  const [files, setFiles] = useState<File[]>([])
  const [dragging, setDragging] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    dialogRef.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  const applyFiles = (incoming: FileList | null) => {
    if (!incoming) return
    const next = Array.from(incoming)
    const total = next.reduce((acc, f) => acc + f.size, 0)
    if (total > MAX_BYTES) {
      setError('Selected files exceed the 25 MB limit.')
      return
    }
    setError(null)
    setFiles(next)
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragging(false)
    applyFiles(event.dataTransfer.files)
  }

  const handleSubmit = async () => {
    if (files.length === 0) {
      setError('Select a .zip bundle or pipeline files including run.json.')
      return
    }
    setUploading(true)
    setError(null)
    try {
      const result = await uploadBundle(files)
      setFiles([])
      onUploaded(result.run)
      onClose()
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Upload failed.',
      )
    } finally {
      setUploading(false)
    }
  }

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.16 }}
          onClick={onClose}
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-[2px]"
        >
          <motion.div
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="upload-modal-title"
            tabIndex={-1}
            initial={{ opacity: 0, scale: 0.96, y: 12 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 12 }}
            transition={{ type: 'spring', stiffness: 360, damping: 30 }}
            onClick={(e) => e.stopPropagation()}
            className="refract-panel w-full max-w-lg rounded-xl text-[var(--fg)] overflow-hidden"
          >
            <div className="flex items-center justify-between px-6 py-4 border-b border-[var(--border)]">
              <h2 id="upload-modal-title" className="text-[15px] font-semibold tracking-tight">
                Upload pipeline run bundle
              </h2>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close upload dialog"
                className="p-1.5 rounded-md text-[var(--fg-subtle)] hover:text-[var(--fg)] hover:bg-[var(--surface-subtle)] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-6 space-y-4">
              <div
                onDragOver={(e) => {
                  e.preventDefault()
                  setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={handleDrop}
                onClick={() => inputRef.current?.click()}
                className={`border border-dashed rounded-lg p-7 text-center cursor-pointer transition-colors ${
                  dragging
                    ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                    : 'border-[var(--border-strong)] bg-[var(--bg)]/60 hover:border-[var(--accent)]'
                }`}
              >
                <UploadSimple
                  className="w-6 h-6 mx-auto mb-2.5 text-[var(--fg-subtle)]"
                  weight="duotone"
                  aria-hidden="true"
                />
                <p className="text-sm font-medium">
                  Drop a <span className="font-mono">.zip</span> archive or bundle files here
                </p>
                <p className="text-xs text-[var(--fg-subtle)] mt-1.5">
                  <span className="font-mono">run.json</span> (required), optional{' '}
                  <span className="font-mono">metrics.csv</span> &amp;{' '}
                  <span className="font-mono">*.log</span> files. Max 25 MB.
                </p>
                <input
                  ref={inputRef}
                  type="file"
                  multiple
                  accept=".zip,.json,.csv,.log,.txt"
                  onChange={(e) => applyFiles(e.target.files)}
                  className="hidden"
                />
              </div>

              {files.length > 0 && (
                <div className="border border-[var(--border)] rounded-lg bg-[var(--bg)] divide-y divide-[var(--border)] max-h-36 overflow-y-auto panel-scroll">
                  {files.map((file) => (
                    <div
                      key={`${file.name}-${file.size}`}
                      className="px-3.5 py-2 flex items-center justify-between text-xs font-mono"
                    >
                      <span className="truncate">{file.name}</span>
                      <span className="text-[var(--fg-subtle)] shrink-0 ml-3 tabular-nums">
                        {(file.size / 1024).toFixed(1)} KB
                      </span>
                    </div>
                  ))}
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

              <p className="text-[11px] text-[var(--fg-subtle)] leading-relaxed">
                Stored locally under <span className="font-mono">runs/_uploads/</span> and validated
                against <span className="font-mono">RunBundle</span>. Secrets in configs and logs
                are automatically redacted.
              </p>
            </div>

            <div className="flex items-center justify-end gap-2.5 px-6 py-4 border-t border-[var(--border)]">
              <button
                type="button"
                onClick={onClose}
                className="h-9 px-4 text-xs font-medium rounded-md border border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleSubmit()}
                disabled={uploading || files.length === 0}
                className="h-9 px-4 text-xs font-medium rounded-md bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-white disabled:opacity-45 disabled:cursor-not-allowed active:scale-[0.98] transition-all cursor-pointer"
              >
                {uploading ? 'Uploading…' : 'Upload & inspect'}
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
