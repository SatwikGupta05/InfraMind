export type StageStatus = 'success' | 'failed' | 'stalled' | 'skipped'
export type TerminalStatus = 'failed' | 'stalled'
export type Severity = 'info' | 'warning' | 'critical'
export type RetrievalMode = 'hybrid' | 'bm25_only'
export type RunSource = 'demo' | 'upload'
export type ExportFormat = 'markdown' | 'json' | 'html'

export interface HealthInfo {
  status: string
  has_gemini_key: boolean
  default_baseline: string
  llm_model: string
  embed_model: string
}

export interface RunSummary {
  run_id: string
  pipeline: string | null
  created_at: string | null
  stage_count: number
  failure_point: string | null
  failure_status: TerminalStatus | null
  source: RunSource
  has_metrics: boolean
  has_logs: boolean
}

export interface StageDetail {
  index: number
  name: string
  deps: string[]
  status: StageStatus
  effective_status: StageStatus
  is_failure_point: boolean
  duration_s: number | null
  tool_version: string | null
  error: string | null
  log_lines: number
  log_errors: number
  log_warnings: number
  log_file: string | null
  cpu_pct: number | null
  mem_mb: number | null
  rows: number | null
  config: Record<string, unknown>
}

export interface FirstFailure {
  stage: string
  status: TerminalStatus
  error: string | null
  last_error_line: string | null
  log_lines: number
  index: number
}

export interface DiffEntry {
  id: string
  stage: string
  field: string
  baseline: unknown
  current: unknown
  severity: Severity
  note: string | null
}

export interface RunDetail {
  run_id: string
  baseline_run_id: string | null
  source: RunSource
  pipeline: string | null
  created_at: string | null
  config: Record<string, unknown>
  stages: StageDetail[]
  first_failure: FirstFailure | null
  diffs: DiffEntry[]
}

export interface LogLine {
  line_no: number
  ts: string | null
  level: string
  message: string
}

export interface LogsResponse {
  run_id: string
  stage: string
  log_file: string | null
  total_lines: number
  lines: LogLine[]
}

export interface Citation {
  id: string
  kind: 'log' | 'metric' | 'diff'
  stage: string
  path: string | null
  line: number | null
  text: string | null
}

export interface Finding {
  claim: string
  citation_ids: string[]
}

export interface Report {
  run_id: string
  run_started_at: string | null
  baseline_run_id: string | null
  failure_point: string | null
  failure_status: TerminalStatus | null
  suspected_cause: string | null
  confidence: number | null
  confidence_label: 'High' | 'Medium' | 'Low / insufficient' | null
  insufficient_evidence: boolean
  diff_items: DiffEntry[]
  diff_checked: string[]
  evidence_for: Finding[]
  evidence_against: Finding[]
  ruled_out: Finding[]
  missing_data: string[]
  next_check: string | null
  citations: Citation[]
  generated_at: string | null
}

export interface AnalyzeResponse {
  report: Report
  diffs: DiffEntry[]
  stages: StageDetail[]
  latency_ms: number
  mode: RetrievalMode
  abstention_gate: boolean
}

export interface UploadResponse {
  run: RunSummary
}

export interface ChatTurn {
  role: 'user' | 'assistant'
  content: string
}

export interface ChatResponse {
  answer: string | null
  recommendation: string | null
  unconfirmed: string | null
  citation_ids: string[]
  citations: Citation[]
  insufficient_evidence: boolean
  retrieved_chunks: number
  mode: RetrievalMode
  latency_ms: number
}
