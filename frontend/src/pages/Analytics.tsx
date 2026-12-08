import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Empty, Loading, PageHeader, Panel, Pill } from '../components/ui'
import Chart from '../components/Chart'
import { analyticsApi } from '../api/service'
import { getToken } from '../api/client'
import type { NLQueryResult } from '../types'

interface HistoryItem {
  id: string
  question: string
  at: string
  result?: NLQueryResult
  pending?: boolean
}

const DEFAULT_EXAMPLES = [
  '各部门人才数量分布',
  '近半年测评平均分变化趋势',
  '哪些岗位存在人才缺口？',
  '高潜人才按学历分布',
  '培训完成率最低的三个部门',
  '岗位匹配度 85 分以上的人才',
]

function fmtTime(d = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/** 数字右对齐表格 */
function ResultTable({ result }: { result: NLQueryResult }) {
  const cols = result.columns ?? []
  const rows = result.data ?? []
  if (cols.length === 0) return <Empty>查询没有返回列定义</Empty>
  if (rows.length === 0) return <Empty>查询结果为空，换个口径再问一次。</Empty>
  return (
    <div style={{ overflowX: 'auto' }}>
      <table className="table table--compact">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c.key} className={c.type === 'number' ? 'num' : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {cols.map((c) => {
                const v = row[c.key]
                const numeric = c.type === 'number' || typeof v === 'number'
                return (
                  <td key={c.key} className={numeric ? 'num' : undefined}>
                    {v === null || v === undefined || v === '' ? <span className="muted">–</span> : String(v)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function InsightCard({ result }: { result: NLQueryResult }) {
  return (
    <div
      className="panel"
      style={{ borderLeft: '2px solid var(--accent)', padding: '18px 20px' }}
    >
      <div className="row" style={{ gap: 10, marginBottom: 10 }}>
        <div className="panel__title">智能解读</div>
        <Pill tone="info">{result.mode === 'llm' ? 'AI 生成' : result.mode || '规则生成'}</Pill>
        {typeof result.latency_ms === 'number' ? (
          <span className="muted small num" style={{ marginLeft: 'auto' }}>
            耗时 {result.latency_ms} ms
          </span>
        ) : null}
      </div>
      <p style={{ fontSize: 14.5, lineHeight: 1.85, color: 'var(--text)' }}>{result.insight || '本次查询没有生成解读'}</p>
      {(result.suggestions ?? []).length > 0 ? (
        <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--rule)' }}>
          <div className="muted small" style={{ marginBottom: 8 }}>
            可以继续关注
          </div>
          <ul className="stack" style={{ gap: 7 }}>
            {result.suggestions.map((s, i) => (
              <li key={i} style={{ display: 'flex', gap: 8, fontSize: 13.5, lineHeight: 1.65 }}>
                <span className="muted num" style={{ flex: 'none' }}>
                  {String(i + 1).padStart(2, '0')}
                </span>
                <span>{s}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  )
}

export default function Analytics() {
  const [examples, setExamples] = useState<string[]>(DEFAULT_EXAMPLES)
  const [question, setQuestion] = useState('')
  const [history, setHistory] = useState<HistoryItem[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [reportBusy, setReportBusy] = useState(false)
  const [reportError, setReportError] = useState('')
  const [reportFile, setReportFile] = useState<{ file_id: string; filename: string; download_url: string } | null>(null)
  const inputRef = useRef<HTMLTextAreaElement | null>(null)

  useEffect(() => {
    let alive = true
    analyticsApi
      .examples()
      .then((list) => {
        if (alive && Array.isArray(list) && list.length > 0) setExamples(list)
      })
      .catch(() => {
        /* 示例接口不可用时用内置问句 */
      })
    return () => {
      alive = false
    }
  }, [])

  const active = history.find((h) => h.id === activeId) ?? history[0] ?? null
  const result = active?.result ?? null

  const runQuery = useCallback(async (q: string) => {
    const text = q.trim()
    if (!text || busy) return
    const id = `q${Date.now()}`
    setBusy(true)
    setError('')
    setReportFile(null)
    setReportError('')
    setQuestion('')
    setActiveId(id)
    setHistory((prev) => [{ id, question: text, at: fmtTime(), pending: true }, ...prev])
    try {
      const res = await analyticsApi.query(text)
      setHistory((prev) => prev.map((h) => (h.id === id ? { ...h, result: res, pending: false } : h)))
    } catch (e) {
      const msg = e instanceof Error ? e.message : '查询失败'
      setError(msg)
      setHistory((prev) => prev.filter((h) => h.id !== id))
    } finally {
      setBusy(false)
    }
  }, [busy])

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    void runQuery(question)
  }

  const generateReport = async () => {
    if (!active) return
    setReportBusy(true)
    setReportError('')
    setReportFile(null)
    try {
      const file = await analyticsApi.report({ question: active.question, format: 'docx' })
      setReportFile(file)
    } catch (e) {
      setReportError(e instanceof Error ? e.message : '报告生成失败')
    } finally {
      setReportBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title="自然语言问数"
        sub="只回答已经核定口径的问题。对不上的问题不会编一个查询"
        actions={
          <button className="btn" onClick={() => void generateReport()} disabled={!active || reportBusy}>
            {reportBusy ? '生成中…' : '生成分析报告'}
          </button>
        }
      />

      <div
        className="grid"
        style={{ gridTemplateColumns: '236px minmax(0, 1fr)', gap: 20, alignItems: 'stretch' }}
      >
        {/* ---------- 左：历史问答 ---------- */}
        <Panel title="问数历史" desc="点回看当时的结论" flush>
          <div style={{ maxHeight: 'calc(100vh - 260px)', overflowY: 'auto', padding: '4px 0 8px' }}>
            {history.length === 0 ? (
              <div style={{ padding: '0 16px' }}>
                <Empty>还没有提问记录</Empty>
              </div>
            ) : (
              <ul>
                {history.map((h) => {
                  const on = active?.id === h.id
                  return (
                    <li key={h.id}>
                      <button
                        onClick={() => setActiveId(h.id)}
                        aria-current={on ? 'true' : undefined}
                        style={{
                          width: '100%',
                          textAlign: 'left',
                          padding: '9px 16px',
                          border: 0,
                          borderLeft: `2px solid ${on ? 'var(--text)' : 'transparent'}`,
                          background: on ? 'var(--active)' : 'transparent',
                          cursor: 'pointer',
                          font: 'inherit',
                          color: 'var(--text)',
                        }}
                      >
                        <div className="small" style={{ lineHeight: 1.45, fontWeight: on ? 500 : 400 }}>
                          {h.question}
                        </div>
                        <div className="small muted num" style={{ fontSize: 11, marginTop: 2 }}>
                          {h.pending ? '查询中…' : h.at}
                        </div>
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </Panel>

        {/* ---------- 右：主区 ---------- */}
        <div className="stack">
          <Panel>
            <form onSubmit={onSubmit}>
              <label className="field">
                <span className="field__label" style={{ fontSize: 13 }}>
                  用一句话问人才数据
                </span>
                <div className="row" style={{ gap: 8, alignItems: 'flex-end' }}>
                  <textarea
                    ref={inputRef}
                    className="textarea"
                    style={{ minHeight: 56, flex: 1, fontSize: 15, lineHeight: 1.6 }}
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault()
                        void runQuery(question)
                      }
                    }}
                    placeholder="例如：各部门人才数量分布及占比"
                    disabled={busy}
                    aria-label="自然语言问数输入"
                  />
                  <button className="btn btn--primary" type="submit" disabled={busy || !question.trim()} style={{ height: 44 }}>
                    {busy ? '查询中…' : '查询'}
                  </button>
                </div>
              </label>
            </form>
            <div className="row" style={{ gap: 8, flexWrap: 'wrap', marginTop: 14 }}>
              {examples.slice(0, 6).map((s) => (
                <button
                  key={s}
                  onClick={() => setQuestion(s)}
                  title="点击填入问题"
                  style={{
                    padding: '5px 10px',
                    fontSize: 12.5,
                    background: 'var(--raised)',
                    border: '1px solid transparent',
                    borderRadius: 999,
                    cursor: 'pointer',
                    color: 'var(--muted)',
                  }}
                >
                  {s}
                </button>
              ))}
            </div>
          </Panel>

          {error ? (
            <Panel title="查询失败">
              <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 12, alignItems: 'center' }}>
                <span style={{ color: 'var(--negative)' }}>{error}</span>
                <button className="btn btn--sm" onClick={() => void runQuery(active?.question ?? '')}>
                  重试
                </button>
              </div>
            </Panel>
          ) : null}

          {reportError ? (
            <div className="panel panel--raised" style={{ padding: '10px 14px', fontSize: 13, color: 'var(--negative)' }}>
              报告生成失败：{reportError}
            </div>
          ) : null}

          {reportFile ? (
            <div className="panel panel--raised" style={{ padding: '12px 14px', fontSize: 13 }}>
              <div className="row" style={{ gap: 10 }}>
                <span>分析报告已生成：{reportFile.filename}</span>
                <button
                  className="btn btn--sm"
                  onClick={async () => {
                    const url = reportFile.download_url || analyticsApi.downloadUrl(reportFile.file_id)
                    const resp = await fetch(url, { headers: { Authorization: `Bearer ${getToken()}` } })
                    if (!resp.ok) return
                    const blob = await resp.blob()
                    const a = document.createElement('a')
                    a.href = URL.createObjectURL(blob)
                    a.download = reportFile.filename
                    a.click()
                    URL.revokeObjectURL(a.href)
                  }}
                  style={{ marginLeft: 'auto' }}
                >
                  下载
                </button>
                <button className="btn btn--sm btn--ghost" onClick={() => setReportFile(null)}>
                  收起
                </button>
              </div>
            </div>
          ) : null}

          {busy && !result ? (
            <Panel title="正在理解问题">
              <Loading rows={4} />
            </Panel>
          ) : null}

          {!busy && !result && !error ? (
            <Panel>
              <div style={{ padding: '28px 0', textAlign: 'center' }}>
                <div style={{ fontSize: 15, fontWeight: 500 }}>把问题写清楚，系统负责把它变成查询</div>
                <div className="small muted" style={{ marginTop: 8, lineHeight: 1.8 }}>
                  问法要落在左侧示例那十几条口径里。
                  <br />
                  对不上的问题会直接拒绝，不会改成查人数。
                </div>
              </div>
            </Panel>
          ) : null}

          {result?.mode === 'refused' ? (
            <Panel title="这个问题没有核定口径">
              <p style={{ margin: '0 0 12px', lineHeight: 1.6 }}>{result.insight}</p>
              <div className="small muted" style={{ marginBottom: 8 }}>可以改问这些：</div>
              <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
                {(result.suggestions ?? []).map((s) => (
                  <button key={s} className="btn btn--sm" type="button" onClick={() => void runQuery(s)}>
                    {s}
                  </button>
                ))}
              </div>
            </Panel>
          ) : result ? (
            <>
              <div className="row" style={{ gap: 10 }}>
                <div className="muted small" style={{ marginLeft: 'auto' }}>
                  问题：{active?.question}
                </div>
              </div>

              {/* 1. 智能解读 —— 屏幕的答案，最显眼 */}
              <InsightCard result={result} />

              {/* 2. 图表 */}
              <Panel
                title={result.chart?.title || '查询结果图'}
                desc={`${result.chart?.type ?? 'bar'} 图 · 单系列`}
              >
                <Chart spec={result.chart} data={result.data} height={280} emptyText="查询结果为空，无法出图" />
              </Panel>

              {/* 3. 数据表格 */}
              <Panel title="明细数据" desc={`${result.data?.length ?? 0} 行 · 数字列右对齐`}>
                <ResultTable result={result} />
              </Panel>

              {/* 4. 折叠查询逻辑 */}
              <Panel>
                <details>
                  <summary className="link-btn" style={{ fontSize: 13, cursor: 'pointer' }}>
                    查询逻辑（可复核口径）
                  </summary>
                  <pre
                    className="mono"
                    style={{
                      marginTop: 12,
                      padding: '12px 14px',
                      background: 'var(--raised)',
                      borderRadius: 'var(--radius-control)',
                      fontSize: 12,
                      lineHeight: 1.7,
                      color: 'var(--muted)',
                      overflowX: 'auto',
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word',
                    }}
                  >
                    {result.sql_preview || '（本次查询未返回查询语句预览）'}
                  </pre>
                </details>
              </Panel>
            </>
          ) : null}
        </div>
      </div>
    </>
  )
}
