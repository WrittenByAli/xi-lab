import { Component, type ErrorInfo, type ReactNode } from 'react'
import Notice from '../ui/Notice'

/**
 * Keeps a rendering error in one page from blanking the whole app (header,
 * navigation and all). Shell keys it by path, so navigating away resets it.
 */
export default class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('XI-Lab page error:', error, info.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="py-12">
        <Notice tone="error" title="This page hit an unexpected error">
          <p>{this.state.error.message}</p>
          <button
            type="button"
            className="mt-2 text-[13px] font-medium text-ink underline underline-offset-2 cursor-pointer"
            onClick={() => this.setState({ error: null })}
          >
            Try again
          </button>
        </Notice>
      </div>
    )
  }
}
