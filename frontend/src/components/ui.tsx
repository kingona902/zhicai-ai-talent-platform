import type { ReactNode } from 'react'

interface PageHeaderProps {
  title: string
  sub?: ReactNode
  actions?: ReactNode
}

export function PageHeader({ title, sub, actions }: PageHeaderProps) {
  return (
    <div className="page-head">
      <div>
        <h1 className="page-head__title">{title}</h1>
        {sub ? <div className="page-head__sub">{sub}</div> : null}
      </div>
      {actions ? <div className="page-head__actions">{actions}</div> : null}
    </div>
  )
}

interface PanelProps {
  title?: ReactNode
  desc?: ReactNode
  action?: ReactNode
  children: ReactNode
  flush?: boolean
  raised?: boolean
  style?: React.CSSProperties
  className?: string
}

export function Panel({ title, desc, action, children, flush, raised, style, className }: PanelProps) {
  return (
    <section className={['panel', raised ? 'panel--raised' : '', className || ''].join(' ').trim()} style={style}>
      {title ? (
        <header className="panel__head">
          <div>
            <div className="panel__title">{title}</div>
            {desc ? <div className="panel__desc">{desc}</div> : null}
          </div>
          {action ? <div className="panel__action">{action}</div> : null}
        </header>
      ) : null}
      <div className={flush ? 'panel__body panel__body--flush' : 'panel__body'}>{children}</div>
    </section>
  )
}

export function KpiStrip({
  items,
}: {
  items: { label: string; value: ReactNode; unit?: string; delta?: string; deltaDir?: 'up' | 'down' | 'flat' }[]
}) {
  return (
    <div className="kpi-strip">
      {items.map((k) => (
        <div className="kpi-cell" key={k.label}>
          <div className="kpi-cell__label">{k.label}</div>
          <div className="kpi-cell__value">
            {k.value}
            {k.unit ? <span className="kpi-cell__unit">{k.unit}</span> : null}
          </div>
          {k.delta ? (
            <div
              className={[
                'kpi-cell__delta',
                k.deltaDir === 'up' ? 'kpi-cell__delta--up' : '',
                k.deltaDir === 'down' ? 'kpi-cell__delta--down' : '',
              ]
                .join(' ')
                .trim()}
            >
              {k.delta}
            </div>
          ) : null}
        </div>
      ))}
    </div>
  )
}

export function Pill({ tone, children }: { tone?: 'positive' | 'negative' | 'warning' | 'info'; children: ReactNode }) {
  return <span className={['pill', tone ? `pill--${tone}` : ''].join(' ').trim()}>{children}</span>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div className="stack" style={{ gap: 10 }}>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skel" style={{ width: `${100 - i * 12}%` }} />
      ))}
    </div>
  )
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="row" style={{ marginBottom: 12 }}>
      <div className="panel__title">{children}</div>
      {action ? <div style={{ marginLeft: 'auto' }}>{action}</div> : null}
    </div>
  )
}

/** 中文状态 → 胶囊色调 */
export function statusTone(status: string): 'positive' | 'negative' | 'warning' | 'info' | undefined {
  const s = status.toLowerCase()
  if (['completed', 'passed', 'success', 'active', 'done', 'online', 'hired', '优秀', '达标'].includes(s)) return 'positive'
  if (['failed', 'error', 'rejected', 'offline', '离职', '不达标'].includes(s)) return 'negative'
  if (['pending', 'warning', 'timeout', 'risk', '待办', '待处理', '滞后'].includes(s)) return 'warning'
  if (['running', 'processing', '进行中', '执行中'].includes(s)) return 'info'
  return undefined
}
