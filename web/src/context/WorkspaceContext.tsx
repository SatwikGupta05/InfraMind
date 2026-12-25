import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  type ReactNode,
} from 'react'
import {
  analyzeRun,
  ApiError,
  deleteUpload,
  fetchHealth,
  fetchRunDetail,
  fetchRuns,
  fetchStageLogs,
} from '../api/client'
import type {
  AnalyzeResponse,
  Citation,
  HealthInfo,
  LogLine,
  RetrievalMode,
  RunDetail,
  RunSummary,
} from '../types/inframind'

export type WorkbenchTab = 'diagnosis' | 'logs' | 'diffs' | 'stages' | 'config'
export type DrawerTab = 'log' | 'diff'
export type ThemeMode = 'light' | 'dark'

export interface ActiveCitation {
  id: string
  kind: 'log' | 'metric' | 'diff'
  stage: string
  lineStart: number | null
  lineEnd: number | null
}

interface State {
  health: HealthInfo | null
  runs: RunSummary[]
  selectedRunId: string | null
  selectedBaselineId: string | null
  runDetail: RunDetail | null
  snapshotLines: LogLine[]
  snapshotLogFile: string | null
  analysis: AnalyzeResponse | null
  mode: RetrievalMode
  abstentionGate: boolean
  activeStage: string | null
  activeCitation: ActiveCitation | null
  workbenchTab: WorkbenchTab
  drawerTab: DrawerTab
  evidenceOpen: boolean
  chatOpen: boolean
  mobileMenuOpen: boolean
  loadingRuns: boolean
  loadingDetail: boolean
  analyzing: boolean
  error: string | null
  theme: ThemeMode
}

type Action =
  | { type: 'SET_HEALTH'; payload: HealthInfo }
  | { type: 'SET_RUNS_LOADING'; payload: boolean }
  | { type: 'SET_RUNS'; payload: RunSummary[] }
  | { type: 'SELECT_RUN'; runId: string; baselineId: string | null }
  | { type: 'SELECT_BASELINE'; baselineId: string | null }
  | { type: 'SET_DETAIL_LOADING'; payload: boolean }
  | { type: 'SET_DETAIL'; payload: RunDetail }
  | { type: 'SET_SNAPSHOT'; lines: LogLine[]; logFile: string | null }
  | { type: 'SET_ANALYZING'; payload: boolean }
  | { type: 'SET_ANALYSIS'; payload: AnalyzeResponse | null }
  | { type: 'SET_MODE'; payload: RetrievalMode }
  | { type: 'SET_GATE'; payload: boolean }
  | { type: 'FOCUS_STAGE'; stage: string; openLogs?: boolean }
  | { type: 'OPEN_CITATION'; citation: ActiveCitation; tab: DrawerTab }
  | { type: 'CLOSE_EVIDENCE' }
  | { type: 'SET_CHAT_OPEN'; open: boolean }
  | { type: 'SET_WORKBENCH_TAB'; tab: WorkbenchTab }
  | { type: 'SET_DRAWER_TAB'; tab: DrawerTab }
  | { type: 'SET_MOBILE_MENU'; open: boolean }
  | { type: 'SET_ERROR'; message: string | null }
  | { type: 'SET_THEME'; theme: ThemeMode }

function initialTheme(): ThemeMode {
  if (typeof window === 'undefined') return 'light'
  const stored = window.localStorage.getItem('inframind-theme')
  if (stored === 'light' || stored === 'dark') return stored
  return 'light'
}

function initialChatOpen(): boolean {
  if (typeof window === 'undefined') return true
  return window.innerWidth >= 1280
}

const initialState: State = {
  health: null,
  runs: [],
  selectedRunId: null,
  selectedBaselineId: null,
  runDetail: null,
  snapshotLines: [],
  snapshotLogFile: null,
  analysis: null,
  mode: 'hybrid',
  abstentionGate: true,
  activeStage: null,
  activeCitation: null,
  workbenchTab: 'diagnosis',
  drawerTab: 'log',
  evidenceOpen: false,
  chatOpen: initialChatOpen(),
  mobileMenuOpen: false,
  loadingRuns: true,
  loadingDetail: false,
  analyzing: false,
  error: null,
  theme: initialTheme(),
}

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case 'SET_HEALTH':
      return { ...state, health: action.payload }
    case 'SET_RUNS_LOADING':
      return { ...state, loadingRuns: action.payload }
    case 'SET_RUNS':
      return { ...state, runs: action.payload, loadingRuns: false }
    case 'SELECT_RUN':
      return {
        ...state,
        selectedRunId: action.runId,
        selectedBaselineId: action.baselineId,
        analysis: null,
        activeCitation: null,
        evidenceOpen: false,
        snapshotLines: [],
        snapshotLogFile: null,
        mobileMenuOpen: false,
        workbenchTab: 'diagnosis',
        error: null,
      }
    case 'SELECT_BASELINE':
      return {
        ...state,
        selectedBaselineId: action.baselineId,
        analysis: null,
        activeCitation: null,
        evidenceOpen: false,
        error: null,
      }
    case 'SET_DETAIL_LOADING':
      return { ...state, loadingDetail: action.payload }
    case 'SET_DETAIL': {
      const nextStage =
        action.payload.first_failure?.stage ?? action.payload.stages[0]?.name ?? null
      return {
        ...state,
        runDetail: action.payload,
        loadingDetail: false,
        activeStage: nextStage,
      }
    }
    case 'SET_SNAPSHOT':
      return { ...state, snapshotLines: action.lines, snapshotLogFile: action.logFile }
    case 'SET_ANALYZING':
      return { ...state, analyzing: action.payload, error: action.payload ? null : state.error }
    case 'SET_ANALYSIS':
      return { ...state, analysis: action.payload, analyzing: false, workbenchTab: 'diagnosis' }
    case 'SET_MODE':
      return { ...state, mode: action.payload }
    case 'SET_GATE':
      return { ...state, abstentionGate: action.payload }
    case 'FOCUS_STAGE':
      return {
        ...state,
        activeStage: action.stage,
        workbenchTab: action.openLogs ? 'logs' : state.workbenchTab,
      }
    case 'OPEN_CITATION':
      return {
        ...state,
        activeStage: action.citation.stage === 'run' ? state.activeStage : action.citation.stage,
        activeCitation: action.citation,
        drawerTab: action.tab,
        evidenceOpen: true,
      }
    case 'CLOSE_EVIDENCE':
      return { ...state, evidenceOpen: false }
    case 'SET_CHAT_OPEN':
      return { ...state, chatOpen: action.open }
    case 'SET_WORKBENCH_TAB':
      return { ...state, workbenchTab: action.tab }
    case 'SET_DRAWER_TAB':
      return { ...state, drawerTab: action.tab }
    case 'SET_MOBILE_MENU':
      return { ...state, mobileMenuOpen: action.open }
    case 'SET_ERROR':
      return {
        ...state,
        error: action.message,
        loadingRuns: false,
        loadingDetail: false,
        analyzing: false,
      }
    case 'SET_THEME':
      return { ...state, theme: action.theme }
    default:
      return state
  }
}

function pickDefaultBaseline(
  runId: string,
  runs: RunSummary[],
  defaultBaseline: string | undefined,
): string | null {
  const ids = new Set(runs.map((r) => r.run_id))
  const current = runs.find((r) => r.run_id === runId)
  if (current?.pipeline) {
    const derived = `${current.pipeline}__good`
    if (ids.has(derived) && derived !== runId) {
      return derived
    }
  }
  if (runId.startsWith('real_') && ids.has('real_good_run') && runId !== 'real_good_run') {
    return 'real_good_run'
  }
  if (defaultBaseline && ids.has(defaultBaseline) && runId !== defaultBaseline) {
    const base = runs.find((r) => r.run_id === defaultBaseline)
    if (!current?.pipeline || !base?.pipeline || base.pipeline === current.pipeline) {
      return defaultBaseline
    }
  }
  const samePipeClean = runs.find(
    (r) => r.failure_point === null && r.run_id !== runId && current?.pipeline && r.pipeline === current.pipeline,
  )
  return samePipeClean ? samePipeClean.run_id : null
}

function parseLineRange(
  citationId: string,
  fallbackLine: number | null,
): [number | null, number | null] {
  const match = /:(\d+)-(\d+)$/.exec(citationId)
  if (match) return [Number(match[1]), Number(match[2])]
  return [fallbackLine, fallbackLine]
}

interface WorkspaceContextValue {
  state: State
  selectRun: (runId: string) => void
  selectBaseline: (baselineId: string | null) => void
  setMode: (mode: RetrievalMode) => void
  setAbstentionGate: (on: boolean) => void
  runAnalysis: () => Promise<void>
  focusStage: (stage: string, openLogs?: boolean) => void
  focusCitation: (citationId: string, citation?: Citation) => void
  focusDiff: (diffId: string, stage: string) => void
  closeEvidence: () => void
  setChatOpen: (open: boolean) => void
  setWorkbenchTab: (tab: WorkbenchTab) => void
  setDrawerTab: (tab: DrawerTab) => void
  setMobileMenuOpen: (open: boolean) => void
  refreshRuns: (selectRunId?: string) => Promise<void>
  removeUpload: (runId: string) => Promise<void>
  toggleTheme: () => void
  clearError: () => void
}

const WorkspaceContext = createContext<WorkspaceContextValue | undefined>(undefined)

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState)

  useEffect(() => {
    const root = document.documentElement
    root.classList.toggle('dark', state.theme === 'dark')
    window.localStorage.setItem('inframind-theme', state.theme)
  }, [state.theme])

  const loadRuns = useCallback(async (selectRunId?: string, signal?: AbortSignal) => {
    dispatch({ type: 'SET_RUNS_LOADING', payload: true })
    try {
      const [health, runs] = await Promise.all([fetchHealth(signal), fetchRuns(signal)])
      dispatch({ type: 'SET_HEALTH', payload: health })
      dispatch({ type: 'SET_RUNS', payload: runs })
      const preferred =
        selectRunId && runs.some((r) => r.run_id === selectRunId)
          ? selectRunId
          : runs.find((r) => r.run_id === 'oom_run')?.run_id ??
            runs.find((r) => r.failure_point !== null)?.run_id ??
            runs[0]?.run_id ??
            null
      if (preferred) {
        const baselineId = pickDefaultBaseline(preferred, runs, health.default_baseline)
        dispatch({ type: 'SELECT_RUN', runId: preferred, baselineId })
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      dispatch({
        type: 'SET_ERROR',
        message: err instanceof Error ? err.message : 'Failed to connect to InfraMind API.',
      })
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void loadRuns(undefined, controller.signal)
    return () => controller.abort()
  }, [loadRuns])

  useEffect(() => {
    if (!state.selectedRunId) return
    const controller = new AbortController()
    dispatch({ type: 'SET_DETAIL_LOADING', payload: true })
    fetchRunDetail(state.selectedRunId, state.selectedBaselineId, controller.signal)
      .then((detail) => {
        dispatch({ type: 'SET_DETAIL', payload: detail })
        const excerptStage = detail.first_failure?.stage ?? detail.stages[0]?.name
        if (excerptStage) {
          return fetchStageLogs(detail.run_id, excerptStage, { signal: controller.signal }).then(
            (res) => {
              const important = res.lines.filter(
                (l) => l.level === 'ERROR' || l.level === 'WARN',
              )
              const chosen = important.length > 0 ? important.slice(-8) : res.lines.slice(-6)
              dispatch({ type: 'SET_SNAPSHOT', lines: chosen, logFile: res.log_file })
            },
          )
        }
        return undefined
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        dispatch({
          type: 'SET_ERROR',
          message: err instanceof Error ? err.message : 'Failed to load run details.',
        })
      })
    return () => controller.abort()
  }, [state.selectedRunId, state.selectedBaselineId])

  const selectRun = useCallback(
    (runId: string) => {
      const baselineId = pickDefaultBaseline(runId, state.runs, state.health?.default_baseline)
      dispatch({ type: 'SELECT_RUN', runId, baselineId })
    },
    [state.runs, state.health?.default_baseline],
  )

  const selectBaseline = useCallback((baselineId: string | null) => {
    dispatch({ type: 'SELECT_BASELINE', baselineId })
  }, [])

  const setMode = useCallback((mode: RetrievalMode) => {
    dispatch({ type: 'SET_MODE', payload: mode })
  }, [])

  const setAbstentionGate = useCallback((on: boolean) => {
    dispatch({ type: 'SET_GATE', payload: on })
  }, [])

  const runAnalysis = useCallback(async () => {
    if (!state.selectedRunId) return
    dispatch({ type: 'SET_ANALYZING', payload: true })
    try {
      const result = await analyzeRun({
        run_id: state.selectedRunId,
        baseline_id: state.selectedBaselineId,
        mode: state.mode,
        k: 6,
        abstention_gate: state.abstentionGate,
      })
      dispatch({ type: 'SET_ANALYSIS', payload: result })
    } catch (err) {
      dispatch({
        type: 'SET_ERROR',
        message:
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : 'Analysis failed.',
      })
    }
  }, [state.selectedRunId, state.selectedBaselineId, state.mode, state.abstentionGate])

  const focusStage = useCallback((stage: string, openLogs = false) => {
    dispatch({ type: 'FOCUS_STAGE', stage, openLogs })
  }, [])

  const focusCitation = useCallback(
    (citationId: string, citation?: Citation) => {
      const isDiff = citation?.kind === 'diff' || citationId.startsWith('diff:')
      if (isDiff) {
        const diffStage = citation?.stage ?? citationId.split(':')[1] ?? state.activeStage ?? ''
        dispatch({
          type: 'OPEN_CITATION',
          citation: {
            id: citationId,
            kind: 'diff',
            stage: diffStage,
            lineStart: null,
            lineEnd: null,
          },
          tab: 'diff',
        })
        return
      }
      const [lineStart, lineEnd] = parseLineRange(citationId, citation?.line ?? null)
      const logStage = citation?.stage ?? citationId.split(':')[1] ?? state.activeStage ?? ''
      dispatch({
        type: 'OPEN_CITATION',
        citation: { id: citationId, kind: 'log', stage: logStage, lineStart, lineEnd },
        tab: 'log',
      })
    },
    [state.activeStage],
  )

  const focusDiff = useCallback((diffId: string, stage: string) => {
    dispatch({
      type: 'OPEN_CITATION',
      citation: { id: diffId, kind: 'diff', stage, lineStart: null, lineEnd: null },
      tab: 'diff',
    })
  }, [])

  const closeEvidence = useCallback(() => {
    dispatch({ type: 'CLOSE_EVIDENCE' })
  }, [])

  const setChatOpen = useCallback((open: boolean) => {
    dispatch({ type: 'SET_CHAT_OPEN', open })
  }, [])

  const setWorkbenchTab = useCallback((tab: WorkbenchTab) => {
    dispatch({ type: 'SET_WORKBENCH_TAB', tab })
  }, [])

  const setDrawerTab = useCallback((tab: DrawerTab) => {
    dispatch({ type: 'SET_DRAWER_TAB', tab })
  }, [])

  const setMobileMenuOpen = useCallback((open: boolean) => {
    dispatch({ type: 'SET_MOBILE_MENU', open })
  }, [])

  const refreshRuns = useCallback(
    async (nextSelect?: string) => {
      await loadRuns(nextSelect)
    },
    [loadRuns],
  )

  const removeUpload = useCallback(
    async (runId: string) => {
      try {
        await deleteUpload(runId)
        await loadRuns(state.selectedRunId === runId ? undefined : state.selectedRunId ?? undefined)
      } catch (err) {
        dispatch({
          type: 'SET_ERROR',
          message: err instanceof Error ? err.message : 'Failed to delete uploaded run.',
        })
      }
    },
    [loadRuns, state.selectedRunId],
  )

  const toggleTheme = useCallback(() => {
    dispatch({ type: 'SET_THEME', theme: state.theme === 'dark' ? 'light' : 'dark' })
  }, [state.theme])

  const clearError = useCallback(() => {
    dispatch({ type: 'SET_ERROR', message: null })
  }, [])

  const value = useMemo<WorkspaceContextValue>(
    () => ({
      state,
      selectRun,
      selectBaseline,
      setMode,
      setAbstentionGate,
      runAnalysis,
      focusStage,
      focusCitation,
      focusDiff,
      closeEvidence,
      setChatOpen,
      setWorkbenchTab,
      setDrawerTab,
      setMobileMenuOpen,
      refreshRuns,
      removeUpload,
      toggleTheme,
      clearError,
    }),
    [
      state,
      selectRun,
      selectBaseline,
      setMode,
      setAbstentionGate,
      runAnalysis,
      focusStage,
      focusCitation,
      focusDiff,
      closeEvidence,
      setChatOpen,
      setWorkbenchTab,
      setDrawerTab,
      setMobileMenuOpen,
      refreshRuns,
      removeUpload,
      toggleTheme,
      clearError,
    ],
  )

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext)
  if (!ctx) throw new Error('useWorkspace must be used within WorkspaceProvider')
  return ctx
}
