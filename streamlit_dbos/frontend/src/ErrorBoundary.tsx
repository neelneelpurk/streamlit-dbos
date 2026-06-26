import React from "react"
import { Streamlit } from "streamlit-component-lib"

/* ------------------------------------------------------------------ *
 * Error boundary — catches render errors anywhere in the panel and
 * shows a friendly inline message instead of a blank iframe. It still
 * lets Streamlit size the iframe so the message is actually visible.
 * ------------------------------------------------------------------ */

interface ErrorBoundaryProps {
  children: React.ReactNode
}

interface ErrorBoundaryState {
  error: Error | null
}

class ErrorBoundary extends React.Component<
  ErrorBoundaryProps,
  ErrorBoundaryState
> {
  constructor(props: ErrorBoundaryProps) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error }
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    // Surface the failure in the browser console for debugging.
    // eslint-disable-next-line no-console
    console.error("DBOS panel render error:", error, info)
  }

  componentDidUpdate(): void {
    // Re-measure so the error message is fully visible in the iframe.
    if (this.state.error) {
      Streamlit.setFrameHeight()
    }
  }

  render(): React.ReactNode {
    if (this.state.error) {
      return (
        <div className="panel" role="alert">
          <div className="error-boundary">
            <div className="error-boundary-title">
              Something went wrong rendering the workflow panel.
            </div>
            <div className="error-boundary-msg">{this.state.error.message}</div>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

export default ErrorBoundary
