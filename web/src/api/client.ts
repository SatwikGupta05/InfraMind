import type {
  AnalyzeResponse,
  ChatResponse,
  ChatTurn,
  ExportFormat,
  HealthInfo,
  LogsResponse,
  Report,
  RetrievalMode,
  RunDetail,
  RunSummary,
  UploadResponse,
} from '../types/inframind'

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function parseError(response: Response): Promise<ApiError> {
  let message = `Request failed (${response.status})`
  try {
    const data = (await response.json()) as { detail?: unknown }
    if (typeof data.detail === 'string' && data.detail.trim()) {
      message = data.detail
    }
  } catch {
    // keep default HTTP status message
  }
  return new ApiError(response.status, message)
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  if (!response.ok) {
    throw await parseError(response)
  }
  return (await response.json()) as T
}

export function fetchHealth(signal?: AbortSignal): Promise<HealthInfo> {
  return requestJson<HealthInfo>('/api/health', { signal })
}

export async function fetchRuns(signal?: AbortSignal): Promise<RunSummary[]> {
  const data = await requestJson<{ runs: RunSummary[] }>('/api/runs', { signal })
  return data.runs
}

export function fetchRunDetail(
  runId: string,
  baselineId: string | null,
  signal?: AbortSignal,
): Promise<RunDetail> {
  const params = new URLSearchParams()
  if (baselineId) {
    params.set('baseline', baselineId)
  }
  const qs = params.toString()
  const url = `/api/runs/${encodeURIComponent(runId)}${qs ? `?${qs}` : ''}`
  return requestJson<RunDetail>(url, { signal })
}

export function fetchStageLogs(
  runId: string,
  stage: string,
  options?: { q?: string; start?: number; end?: number; signal?: AbortSignal },
): Promise<LogsResponse> {
  const params = new URLSearchParams()
  if (options?.q) params.set('q', options.q)
  if (options?.start) params.set('start', String(options.start))
  if (options?.end) params.set('end', String(options.end))
  const qs = params.toString()
  const url = `/api/runs/${encodeURIComponent(runId)}/logs/${encodeURIComponent(stage)}${
    qs ? `?${qs}` : ''
  }`
  return requestJson<LogsResponse>(url, { signal: options?.signal })
}

export function analyzeRun(
  payload: {
    run_id: string
    baseline_id: string | null
    mode: RetrievalMode
    k?: number
    abstention_gate: boolean
  },
  signal?: AbortSignal,
): Promise<AnalyzeResponse> {
  return requestJson<AnalyzeResponse>('/api/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  })
}

export function sendChatMessage(
  payload: {
    run_id: string
    baseline_id: string | null
    message: string
    history: ChatTurn[]
    mode: RetrievalMode
    k?: number
  },
  signal?: AbortSignal,
): Promise<ChatResponse> {
  return requestJson<ChatResponse>('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  })
}

export async function uploadBundle(files: File[]): Promise<UploadResponse> {
  const form = new FormData()
  for (const file of files) {
    form.append('files', file, file.name)
  }
  return requestJson<UploadResponse>('/api/uploads', {
    method: 'POST',
    body: form,
  })
}

export function deleteUpload(runId: string): Promise<{ deleted: string }> {
  return requestJson<{ deleted: string }>(`/api/uploads/${encodeURIComponent(runId)}`, {
    method: 'DELETE',
  })
}

export async function exportReport(report: Report, format: ExportFormat): Promise<void> {
  const response = await fetch('/api/report/export', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ report, format }),
  })
  if (!response.ok) {
    throw await parseError(response)
  }
  const blob = await response.blob()
  const ext = format === 'markdown' ? 'md' : format
  const filename = `inframind_${report.run_id}.${ext}`
  const objectUrl = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = objectUrl
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(objectUrl)
}
