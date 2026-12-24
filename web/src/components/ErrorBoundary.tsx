import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Warning } from '@phosphor-icons/react'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
  message: string
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || 'Unexpected rendering error.' }
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Recovery UI shown below.
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-[100svh] flex items-center justify-center p-6 bg-[var(--bg)] text-[var(--fg)]">
          <div className="max-w-md w-full border border-[var(--border)] bg-[var(--surface)] rounded-lg p-6">
            <div className="flex items-center gap-2 text-[var(--fail)] font-semibold mb-2">
              <Warning className="w-5 h-5 shrink-0" weight="bold" />
              <span>Something went wrong</span>
            </div>
            <p className="text-sm text-[var(--fg-muted)] mb-5 leading-relaxed">
              {this.state.message}
            </p>
            <button
              type="button"
              onClick={() => this.setState({ hasError: false, message: '' })}
              className="h-9 px-4 text-sm font-medium rounded-md border border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] active:scale-[0.98] transition-transform cursor-pointer"
            >
              Try again
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
