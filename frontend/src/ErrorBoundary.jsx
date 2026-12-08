import React from 'react';
import { AlertTriangle } from 'lucide-react';

export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: '' };
    this.handleReset = this.handleReset.bind(this);
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      message: error?.message || 'An unexpected UI error occurred.',
    };
  }

  componentDidCatch(error, errorInfo) {
    if (import.meta.env.DEV) {
      console.error('[SmartLoan ErrorBoundary] Uncaught UI error:', {
        message: error?.message,
        componentStack: errorInfo?.componentStack,
      });
    }
  }

  handleReset() {
    this.setState({ hasError: false, message: '' });
    if (typeof this.props.onReset === 'function') {
      this.props.onReset();
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <section className="panel empty-state" role="alert">
          <span className="eyebrow"><AlertTriangle size={16} /> Application recovery</span>
          <h2>Something went wrong in the interface</h2>
          <p className="muted">
            {import.meta.env.DEV
              ? this.state.message
              : 'An unexpected rendering issue occurred. You can safely reset this view and continue.'}
          </p>
          <div style={{ display: 'flex', gap: '0.75rem', justifyContent: 'center', marginTop: '1rem' }}>
            <button type="button" className="primary-btn" onClick={this.handleReset}>
              Try Again
            </button>
            <button type="button" className="secondary-btn" onClick={() => window.location.reload()}>
              Reload Page
            </button>
          </div>
        </section>
      );
    }

    return this.props.children;
  }
}
