import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import { matchApi } from '../api/service'
import type { GapWarning, JobRequirement, MatchRules, PageResult } from '../types'
import JobForm from './JobForm'

const STATUS_ZH: Record<string, string> = {
  open: '在招',
  active: '在招',
  running: '招聘中',
  paused: '暂停',
  closed: '已关闭',
  draft: '草稿',
}

const SOURCE_ZH: Record<string, string> = {
  doc: '文档指定',
  family_default: '岗位族默认档',
  manual: '人工设定',
}

const DIM_ZH: Record<string, string> = {
  skill: '技能',
  experience: '经验',
  education: '学历',
  potential: '潜力',
  performance: '绩效',
}

const EDU_ZH: Record<string, string> = {
  high_school: '高中',
  college: '大专',
  bachelor: '本科',
  master: '硕士',
  doctor: '博士',
}

const RISK_ZH: Record<string, string> = {
  high: '高风险',
  medium: '中风险',
  low: '低风险',
  critical: '严重',
}

const riskTone = (r: string): 'negative' | 'warning' | 'positive' | undefined => {
  const s = r.toLowerCase()
  if (['high', 'critical', '严重', '高风险'].includes(s)) return 'negative'
  if (['medium', '中', '中风险'].includes(s)) return 'warning'
  if (['low', '低', '低风险'].includes(s)) return 'positive'
  return undefined
}

function toItems<T>(raw: PageResult<T> | T[]): T[] {
  return Array.isArray(raw) ? raw : (raw as PageResult<T>).items
}

export default function Matches() {
  const nav = useNavigate()
  const [jobs, setJobs] = useState<JobRequirement[]>([])
  const [gaps, setGaps] = useState<GapWarning[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [gapError, setGapError] = useState('')
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [topK, setTopK] = useState(10)
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState('')
  // 表单模式：null=关闭；'create'=新建；JobRequirement=编辑该岗位的匹配规则
  const [formMode, setFormMode] = useState<'create' | JobRequirement | null>(null)

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const j = await matchApi.jobs({ page_size: 50 })
      const items = toItems(j)
      setJobs(items)
      setSelectedId((cur) => cur ?? items[0]?.id ?? null)
      setState('ready')
    } catch (e) {
      setError(e instanceof Error ? e.message : '岗位需求加载失败')
      setState('error')
    }
    try {
      const g = await matchApi.gapWarning()
      setGaps(Array.isArray(g) ? g : [])
      setGapError('')
    } catch (e) {
      setGaps([])
      setGapError(e instanceof Error ? e.message : '岗位空缺预警加载失败')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const selected = useMemo(() => jobs.find((j) => j.id === selectedId) ?? null, [jobs, selectedId])

  const run = async () => {
    if (!selected) return
    setRunning(true)
    setRunError('')
    try {
      const res = await matchApi.run({ job_id: selected.id, top_k: topK })
      nav(`/matches/${res.task_id}`)
    } catch (e) {
      setRunError(e instanceof Error ? e.message : '匹配失败，请稍后重试')
    } finally {
      setRunning(false)
    }
  }

  return (
    <>
      <PageHeader
        title="岗位匹配"
        sub={
          state === 'ready'
            ? `在招岗位 ${jobs.length} 个 · 空缺预警 ${gaps.length} 条 · 匹配结果可逐维度解释`
            : '按岗位画像检索候选人，匹配度按能力、经验、潜力加权计算'
        }
        actions={
          <div className="row" style={{ gap: 8 }}>
            <button className="btn" onClick={() => void load()}>
              刷新
            </button>
            <button className="btn btn--primary" onClick={() => setFormMode('create')}>
              新建岗位需求
            </button>
          </div>
        }
      />

      {state === 'loading' ? (
        <Panel title="岗位需求">
          <Loading rows={5} />
        </Panel>
      ) : null}

      {state === 'error' ? (
        <Panel title="岗位需求">
          <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 12, alignItems: 'center' }}>
            <span>{error || '加载失败'}</span>
            <button className="btn btn--sm" onClick={() => void load()}>
              重试
            </button>
          </div>
        </Panel>
      ) : null}

      {formMode !== null ? (
        <JobForm
          job={formMode === 'create' ? null : formMode}
          onClose={() => setFormMode(null)}
          onSaved={(saved) => {
            setFormMode(null)
            setSelectedId(saved.id)
            void load()
          }}
        />
      ) : null}

      {formMode === null && state === 'ready' ? (
        <div className="grid" style={{ gridTemplateColumns: '340px minmax(0, 1fr)', gap: 24, alignItems: 'start' }}>
          {/* 左栏：岗位列表 */}
          <Panel title="岗位需求" desc={`共 ${jobs.length} 个岗位`} flush>
            <div style={{ maxHeight: 560, overflowY: 'auto', padding: '8px 0 0' }}>
              {jobs.length === 0 ? (
                <div style={{ padding: '0 16px 16px' }}>
                  <Empty>还没有岗位需求，点右上角「新建岗位需求」创建（可上传 JD 文档）。</Empty>
                </div>
              ) : (
                <ul>
                  {jobs.map((j) => {
                    const on = j.id === selectedId
                    return (
                      <li key={j.id}>
                        <button
                          onClick={() => setSelectedId(j.id)}
                          aria-current={on ? 'true' : undefined}
                          style={{
                            width: '100%',
                            textAlign: 'left',
                            padding: '12px 16px',
                            border: 0,
                            borderLeft: `2px solid ${on ? 'var(--text)' : 'transparent'}`,
                            background: on ? 'var(--active)' : 'transparent',
                            cursor: 'pointer',
                            font: 'inherit',
                            color: on ? 'var(--text)' : 'inherit',
                          }}
                        >
                          <div className="row" style={{ justifyContent: 'space-between', gap: 8 }}>
                            <span style={{ fontSize: 13.5, fontWeight: on ? 500 : 400 }}>{j.title}</span>
                            <Pill tone={statusTone(j.status)}>{STATUS_ZH[j.status] ?? j.status}</Pill>
                          </div>
                          <div className="row small muted" style={{ marginTop: 4, gap: 10 }}>
                            <span>{j.dept_name}</span>
                            <span>{j.level}</span>
                            <span className="num" style={{ marginLeft: 'auto' }}>
                              招聘 {j.headcount} 人
                            </span>
                          </div>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          </Panel>

          {/* 右栏：详情 + 预警 */}
          <div className="stack">
            <Panel
              title={selected ? selected.title : '岗位详情'}
              desc={selected ? `${selected.dept_name} · ${selected.level} · ${selected.code}` : '选择左侧岗位查看要求'}
            >
              {!selected ? (
                <Empty>请选择一个岗位</Empty>
              ) : (
                <>
                  <div className="row" style={{ gap: 24, marginBottom: 16, flexWrap: 'wrap' }}>
                    <div>
                      <div className="muted small">招聘人数</div>
                      <div className="num" style={{ fontSize: 20 }}>
                        {selected.headcount}
                        <span className="muted small" style={{ marginLeft: 3 }}>
                          人
                        </span>
                      </div>
                    </div>
                    <div>
                      <div className="muted small">职级</div>
                      <div style={{ fontSize: 20 }}>{selected.level}</div>
                    </div>
                    <div>
                      <div className="muted small">状态</div>
                      <div style={{ marginTop: 4 }}>
                        <Pill tone={statusTone(selected.status)}>{STATUS_ZH[selected.status] ?? selected.status}</Pill>
                      </div>
                    </div>
                    <div style={{ marginLeft: 'auto' }} className="row">
                      <label className="row small" style={{ gap: 6 }}>
                        <span className="muted">返回人数</span>
                        <select
                          className="select"
                          style={{ width: 76 }}
                          value={topK}
                          onChange={(e) => setTopK(Number(e.target.value))}
                        >
                          {[5, 10, 20, 30].map((n) => (
                            <option key={n} value={n}>
                              {n}
                            </option>
                          ))}
                        </select>
                      </label>
                      <button className="btn btn--primary" onClick={() => void run()} disabled={running}>
                        {running ? '匹配中…' : '开始 AI 匹配'}
                      </button>
                    </div>
                  </div>

                  {runError ? (
                    <div style={{ color: 'var(--negative)', fontSize: 13, marginBottom: 12 }} role="alert">
                      {runError}
                    </div>
                  ) : null}

                  {selected.requirements?.length ? (
                    <div style={{ marginBottom: 14 }}>
                      <div className="muted small" style={{ marginBottom: 6 }}>
                        任职要求
                      </div>
                      <ul className="stack" style={{ gap: 6 }}>
                        {selected.requirements.map((r, i) => (
                          <li key={i} style={{ fontSize: 13.5, lineHeight: 1.6, display: 'flex', gap: 8 }}>
                            <span className="muted num" style={{ flex: 'none' }}>
                              {String(i + 1).padStart(2, '0')}
                            </span>
                            <span>{r}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {selected.skills?.length ? (
                    <div className="row" style={{ gap: 6, flexWrap: 'wrap', marginBottom: 14 }}>
                      {selected.skills.map((s) => (
                        <span key={s} className="pill">
                          {s}
                        </span>
                      ))}
                    </div>
                  ) : null}

                  {/* 匹配规则（B 方案）：权重与来源一眼可见，可进去调整 */}
                  <div style={{ marginBottom: 14 }}>
                    <div className="row" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
                      <span className="muted small">匹配规则</span>
                      <button className="link-btn" style={{ fontSize: 12.5 }} onClick={() => setFormMode(selected)}>
                        调整规则
                      </button>
                    </div>
                    <div className="row small muted" style={{ gap: 6, flexWrap: 'wrap' }}>
                      <span className="pill">
                        权重来源：{SOURCE_ZH[selected.match_rules?.weight_source ?? ''] ?? '岗位族默认档'}
                      </span>
                      {selected.match_rules?.hard?.education_min ? (
                        <span className="pill">学历 ≥ {EDU_ZH[selected.match_rules.hard.education_min] ?? selected.match_rules.hard.education_min}</span>
                      ) : null}
                      {selected.match_rules?.hard?.experience_min ? (
                        <span className="pill">经验 ≥ {selected.match_rules.hard.experience_min} 年</span>
                      ) : null}
                      {selected.match_rules?.hard?.level ? (
                        <span className="pill">职级 ≥ {selected.match_rules.hard.level}</span>
                      ) : null}
                      {Object.entries(selected.match_rules?.dimension_weights ?? {}).map(([k, v]) => (
                        <span key={k} className="pill">
                          {DIM_ZH[k] ?? k} {Math.round(v * 100)}%
                        </span>
                      ))}
                    </div>
                  </div>

                  {selected.jd_text ? (
                    <details>
                      <summary className="link-btn" style={{ fontSize: 13 }}>
                        展开岗位说明书原文
                      </summary>
                      <div
                        className="small muted"
                        style={{
                          marginTop: 8,
                          lineHeight: 1.8,
                          whiteSpace: 'pre-wrap',
                          background: 'var(--raised)',
                          borderRadius: 'var(--radius-control)',
                          padding: '12px 14px',
                          maxHeight: 220,
                          overflowY: 'auto',
                        }}
                      >
                        {selected.jd_text}
                      </div>
                    </details>
                  ) : null}
                </>
              )}
            </Panel>

            <Panel title="岗位空缺预警" desc="按编制与在岗人数计算缺口，风险等级用于排优先级" flush>
              <div style={{ padding: '8px 16px 16px' }}>
                {gapError ? (
                  <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                    <span>{gapError}</span>
                    <button className="btn btn--sm" onClick={() => void load()}>
                      重试
                    </button>
                  </div>
                ) : gaps.length === 0 ? (
                  <Empty>当前没有岗位缺口，编制与在岗人数匹配。</Empty>
                ) : (
                  <table className="table">
                    <thead>
                      <tr>
                        <th>岗位</th>
                        <th>部门</th>
                        <th className="num">现有 / 需求</th>
                        <th className="num">缺口</th>
                        <th>风险等级</th>
                        <th>建议</th>
                      </tr>
                    </thead>
                    <tbody>
                      {gaps.map((g) => (
                        <tr key={`${g.position_id}-${g.position}`}>
                          <td className="table__primary">{g.position}</td>
                          <td>{g.dept_name}</td>
                          <td className="num">
                            {g.current} / {g.required}
                          </td>
                          <td className="num" style={{ color: g.gap > 0 ? 'var(--negative)' : 'var(--muted)' }}>
                            {g.gap > 0 ? `-${g.gap}` : '0'}
                          </td>
                          <td>
                            <Pill tone={riskTone(g.risk_level)}>{RISK_ZH[g.risk_level] ?? g.risk_level}</Pill>
                          </td>
                          <td className="small muted" style={{ lineHeight: 1.5 }}>
                            {g.suggestion || '–'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </Panel>
          </div>
        </div>
      ) : null}
    </>
  )
}
