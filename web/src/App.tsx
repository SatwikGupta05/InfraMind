import { useEffect, useState } from 'react'
import { MotionConfig } from 'framer-motion'
import { Warning, X } from '@phosphor-icons/react'
import { ChatView } from './components/ChatView'
import { ConfigViewer } from './components/ConfigViewer'
import { DiagnosisView } from './components/DiagnosisView'
import { DiffTable } from './components/DiffTable'
import { ErrorBoundary } from './components/ErrorBoundary'
import { EvidenceDrawer } from './components/EvidenceDrawer'
import { LandingPage } from './components/LandingPage'
import { LogViewer } from './components/LogViewer'
import { PipelineTimeline } from './components/PipelineTimeline'
import { SidebarRail } from './components/SidebarRail'
import { StageTable } from './components/StageTable'
import { Tab, TabList, TabPanel, Tabs } from './components/Tabs'
import { TopHeader } from './components/TopHeader'
import { UploadModal } from './components/UploadModal'
import { VerdictHero } from './components/VerdictHero'
import {
  useWorkspace,
  WorkspaceProvider,
  type WorkbenchTab,
} from './context/WorkspaceContext'

function Workbench({ onGoHome }: { onGoHome: () => void }) {
  const { state, setWorkbenchTab, clearError, refreshRuns } = useWorkspace()
  const [uploadOpen, setUploadOpen] = useState(false)

  return (
    <div className="min-h-[100svh] flex bg-[var(--bg)] text-[var(--fg)]">
      <SidebarRail onGoHome={onGoHome} onOpenUpload={() => setUploadOpen(true)} />

      <div className="flex-1 min-w-0 flex flex-col">
        <TopHeader />

        {state.error && (
          <div
            role="alert"
            className="border-b border-[var(--fail-border)] bg-[var(--fail-soft)] text-[var(--fail)]"
          >
            <div className="max-w-[1280px] mx-auto px-4 lg:px-8 py-2.5 flex items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <Warning className="w-4 h-4 shrink-0" weight="bold" aria-hidden="true" />
                <span className="truncate">{state.error}</span>
              </div>
              <button
                type="button"
                onClick={clearError}
                aria-label="Dismiss error"
                className="p-0.5 rounded hover:bg-black/10 cursor-pointer shrink-0"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}

        <main className="flex-1 w-full max-w-[1280px] mx-auto px-4 lg:px-8 py-7 lg:py-9 space-y-8 min-w-0">
          <VerdictHero />
          <PipelineTimeline />

          <Tabs
            value={state.workbenchTab}
            onChange={(next) => setWorkbenchTab(next as WorkbenchTab)}
          >
            <TabList label="Diagnostic workspace views">
              <Tab id="diagnosis">Diagnosis</Tab>
              <Tab id="chat">Chat</Tab>
              <Tab id="logs">Logs</Tab>
              <Tab id="diffs" badge={state.runDetail?.diffs.length ?? 0}>
                Diffs
              </Tab>
              <Tab id="stages" badge={state.runDetail?.stages.length ?? 0}>
                Stages
              </Tab>
              <Tab id="config">Config</Tab>
            </TabList>

            <TabPanel id="diagnosis" className="pt-6">
              <DiagnosisView />
            </TabPanel>

            <TabPanel id="chat" className="pt-5">
              <ChatView />
            </TabPanel>

            <TabPanel id="logs" className="pt-5">
              <LogViewer />
            </TabPanel>

            <TabPanel id="diffs" className="pt-5">
              <DiffTable />
            </TabPanel>

            <TabPanel id="stages" className="pt-5">
              <StageTable />
            </TabPanel>

            <TabPanel id="config" className="pt-5">
              <ConfigViewer />
            </TabPanel>
          </Tabs>
        </main>
      </div>

      <EvidenceDrawer />
      <UploadModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onUploaded={(run) => void refreshRuns(run.run_id)}
      />
    </div>
  )
}

function readRoute(): 'home' | 'workbench' {
  if (typeof window === 'undefined') return 'home'
  return window.location.hash.startsWith('#/workbench') ? 'workbench' : 'home'
}

function AppRouter() {
  const [route, setRoute] = useState<'home' | 'workbench'>(readRoute)
  const { selectRun } = useWorkspace()

  useEffect(() => {
    const onHash = () => setRoute(readRoute())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  const goWorkbench = () => {
    window.location.hash = '#/workbench'
    setRoute('workbench')
    window.scrollTo({ top: 0 })
  }

  const goSampleOom = () => {
    selectRun('oom_run')
    goWorkbench()
  }

  const goHome = () => {
    window.location.hash = '#/'
    setRoute('home')
    window.scrollTo({ top: 0 })
  }

  if (route === 'home') {
    return <LandingPage onEnterWorkbench={goWorkbench} onExploreSample={goSampleOom} />
  }
  return <Workbench onGoHome={goHome} />
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <ErrorBoundary>
        <WorkspaceProvider>
          <AppRouter />
        </WorkspaceProvider>
      </ErrorBoundary>
    </MotionConfig>
  )
}
