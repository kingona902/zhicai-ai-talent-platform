import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'

/**
 * 前端错误边界：任何页面组件渲染抛错时，别让整站白屏。
 *
 * 背景（2026-10-24 稳定性加固）：平台原本没有 ErrorBoundary，React 18 下
 * 一棵子树渲染抛异常会卸载整棵树——用户看到的是纯白页面，连导航都没了。
 * 这里兜住：显示可读的错误说明 + 重试按钮，侧边导航与其它页面还能继续用。
 */

interface Props {
  children: ReactNode
  /** 出错时显示的区域名（如「岗位匹配」），便于用户知道哪块坏了 */
  scope?: string
}

interface State {
  error: Error | null
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // 只留控制台，便于排查；不往服务端上报（内网部署，避免额外外联）
    console.error('[界面异常]', this.props.scope || '页面', error, info.componentStack)
  }

  private reset = () => this.setState({ error: null })

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div
        style={{
          margin: 24,
          padding: '28px 32px',
          border: '1px solid var(--border)',
          borderRadius: 'var(--radius-panel, 12px)',
          background: 'var(--surface)',
        }}
        role="alert"
      >
        <div style={{ fontSize: 15, fontWeight: 500, marginBottom: 8 }}>
          {this.props.scope ? `「${this.props.scope}」加载出错了` : '页面加载出错了'}
        </div>
        <div style={{ fontSize: 13, color: 'var(--muted)', lineHeight: 1.8, marginBottom: 18 }}>
          页面渲染时遇到异常，其它页面不受影响。可以先点「重试」；如果反复出现，
          把这段信息发给管理员：<br />
          <code style={{ fontSize: 12 }}>{error.message || String(error)}</code>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <button className="btn btn--primary" onClick={this.reset}>
            重试
          </button>
          <button className="btn" onClick={() => window.location.reload()}>
            重新加载
          </button>
        </div>
      </div>
    )
  }
}
