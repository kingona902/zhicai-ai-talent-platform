import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import Chart from '../components/Chart'
import { trainingApi } from '../api/service'
import type { GrowthPoint, LearningPlan } from '../types'

const TASK_STATUS: Record<string, string> = {
  pending: '未开始',
  not_started: '未开始',
  running: '学习中',
  in_progress: '学习中',
  completed: '已完成',
  done: '已完成',
  failed: '未通过',
  expired: '已过期',
}

const PLAN_STATUS: Record<string, string> = {
  active: '进行中',
  running: '进行中',
  pending: '未开始',
  completed: '已完成',
  paused: '已暂停',
  expired: '已过期',
}

function fmtDate(iso?: string): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

type Metric = 'assessment' | 'training' | 'performance'

const METRIC_LABEL: Record<Metric, string> = {
  assessment: '测评得分',
  training: '培训完成度',
  performance: '绩效指数',
}

/** 进度环（SVG，仅用令牌颜色） */
function ProgressRing({ value, size = 96 }: { value: number; size?: number }) {
  const pct = Math.max(0, Math.min(100, value))
  const stroke = 6
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  return (
    <div style={{ position: 'relative', width: size, height: size, flex: 'none' }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--raised)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="var(--accent)"
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={`${(pct / 100) * c} ${c}`}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </svg>
      <div
        className="num"
        style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: 18,
        }}
      >
        {Math.round(pct)}
        <span className="muted small" style={{ fontSize: 11 }}>
          %
        </span>
      </div>
    </div>
  )
}

export default function TrainingPlan() {
  const { id = '' } = useParams()
  const [plan, setPlan] = useState<LearningPlan | null>(null)
  const [growth, setGrowth] = useState<GrowthPoint[]>([])
  const [growthError, setGrowthError] = useState('')
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [metric, setMetric] = useState<Metric>('training')
  const [reportingId, setReportingId] = useState<number | null>(null)
  // 看课：展开哪门课、已拉到的课程详情（含章节正文）
  const [openCourse, setOpenCourse] = useState<number | null>(null)
  const [courseCache, setCourseCache] = useState<Record<number, { title: string; chapters: { id: number; title: string; content: string; duration_minutes: number }[] }>>({})
  const [courseLoading, setCourseLoading] = useState<number | null>(null)
  const [courseError, setCourseError] = useState('')
  const [reportError, setReportError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const p = await trainingApi.plan(id)
      setPlan(p)
      setState('ready')
      if (p?.talent_id) {
        try {
          const g = await trainingApi.growth(p.talent_id)
          setGrowth(Array.isArray(g) ? g : [])
          setGrowthError('')
        } catch (e) {
          setGrowth([])
          setGrowthError(e instanceof Error ? e.message : '成长轨迹加载失败')
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : '学习计划加载失败')
      setState('error')
    }
  }, [id])

  useEffect(() => {
    void load()
  }, [load])

  const chartData = useMemo(
    () => growth.map((g) => ({ period: g.period, value: g[metric] })),
    [growth, metric],
  )

  /** 展开/收起课程正文。首次展开才拉接口，之后走缓存。 */
  const toggleCourse = async (courseId: number) => {
    if (!courseId) return
    if (openCourse === courseId) {
      setOpenCourse(null)
      return
    }
    setOpenCourse(courseId)
    setCourseError('')
    if (courseCache[courseId]) return
    setCourseLoading(courseId)
    try {
      const c = await trainingApi.course(courseId)
      setCourseCache((prev) => ({
        ...prev,
        [courseId]: { title: c.title, chapters: c.chapters ?? [] },
      }))
    } catch (e) {
      setCourseError(e instanceof Error ? e.message : '课程内容加载失败')
    } finally {
      setCourseLoading(null)
    }
  }

  const reportProgress = async (taskId: number, currentPct: number) => {
    const next = Math.min(100, currentPct + 20)
    setReportingId(taskId)
    setReportError('')
    try {
      await trainingApi.reportProgress({ plan_task_id: taskId, progress: next, duration_min: 30 })
      setNotice(`已上报进度：${currentPct}% → ${next}%`)
      await load()
    } catch (e) {
      setReportError(e instanceof Error ? e.message : '进度上报失败')
    } finally {
      setReportingId(null)
    }
  }

  if (state === 'loading') {
    return (
      <>
        <PageHeader title="学习计划" sub="正在载入计划详情与成长轨迹…" />
        <Panel title="计划">
          <Loading rows={6} />
        </Panel>
      </>
    )
  }

  if (state === 'error' || !plan) {
    return (
      <>
        <PageHeader
          title="学习计划"
          sub="计划任务、能力缺口与成长轨迹"
          actions={
            <button className="btn" onClick={() => void load()}>
              重试
            </button>
          }
        />
        <Panel title="加载失败">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, alignItems: 'center', padding: '12px 0' }}>
            <span style={{ color: 'var(--negative)' }}>{error || '学习计划加载失败'}</span>
            <Link className="btn btn--sm" to="/training">
              返回智能培训
            </Link>
          </div>
        </Panel>
      </>
    )
  }

  const tasks = plan.tasks ?? []
  const doneCount = tasks.filter((t) => ['completed', 'done'].includes(t.status.toLowerCase())).length

  return (
    <>
      <PageHeader
        title={plan.title}
        sub={
          <span>
            {plan.talent_name} · {plan.dept_name} · {fmtDate(plan.start_date)} 至 {fmtDate(plan.end_date)} ·{' '}
            <Link to="/training" style={{ textDecoration: 'underline' }}>
              返回智能培训
            </Link>
          </span>
        }
        actions={
          <>
            <Pill tone={statusTone(plan.status)}>{PLAN_STATUS[plan.status] ?? plan.status}</Pill>
            <button className="btn" onClick={() => void load()}>
              刷新
            </button>
          </>
        }
      />

      {notice ? (
        <div className="panel panel--raised" style={{ padding: '10px 14px', marginBottom: 16, fontSize: 13 }}>
          {notice}
        </div>
      ) : null}

      <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) 360px', gap: 24, alignItems: 'start' }}>
        <div className="stack">
          <Panel title="计划进度" desc="进度来自课程学习记录与考核节点">
            <div className="row" style={{ gap: 24, alignItems: 'center' }}>
              <ProgressRing value={plan.progress} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="row small" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
                  <span className="muted">总体完成度</span>
                  <span className="num">{plan.progress}%</span>
                </div>
                <div className="track">
                  <div
                    className="track__fill"
                    style={{ width: `${Math.max(0, Math.min(100, plan.progress))}%` }}
                  />
                </div>
                <div className="row small muted" style={{ marginTop: 10, gap: 20 }}>
                  <span>
                    课程 <span className="num">{tasks.length}</span> 门
                  </span>
                  <span>
                    已完成 <span className="num">{doneCount}</span> 门
                  </span>
                  <span>
                    能力缺口 <span className="num">{(plan.gaps ?? []).length}</span> 项
                  </span>
                </div>
                {plan.goal ? (
                  <p className="small muted" style={{ marginTop: 12, lineHeight: 1.7 }}>
                    培养目标：{plan.goal}
                  </p>
                ) : null}
              </div>
            </div>
          </Panel>

          <Panel title="能力缺口诊断" desc="当前水平与岗位目标水平的差距，带刻度便于判断优先级">
            {(plan.gaps ?? []).length === 0 ? (
              <Empty>本计划未诊断出能力缺口。</Empty>
            ) : (
              <div className="stack" style={{ gap: 16 }}>
                {plan.gaps.map((g) => {
                  const gap = g.target - g.current
                  return (
                    <div key={g.skill}>
                      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
                        <span style={{ fontSize: 13.5 }}>{g.skill}</span>
                        <span className="small muted num">
                          {g.current} → {g.target}
                          <span style={{ marginLeft: 8, color: gap > 0 ? 'var(--warning)' : 'var(--muted)' }}>
                            缺口 {gap > 0 ? gap : 0}
                          </span>
                        </span>
                      </div>
                      {/* 带刻度的横向条 */}
                      <div style={{ position: 'relative', height: 10 }}>
                        <div className="track" style={{ position: 'absolute', inset: '2px 0', height: 6 }}>
                          <div
                            className="track__fill"
                            style={{ width: `${Math.max(0, Math.min(100, g.current))}%` }}
                          />
                        </div>
                        {[0, 25, 50, 75, 100].map((tick) => (
                          <span
                            key={tick}
                            style={{
                              position: 'absolute',
                              left: `${tick}%`,
                              top: 0,
                              width: 1,
                              height: tick === 0 || tick === 100 ? 10 : 6,
                              background: 'var(--rule)',
                            }}
                          />
                        ))}
                        <span
                          style={{
                            position: 'absolute',
                            left: `${Math.max(0, Math.min(100, g.target))}%`,
                            top: -2,
                            width: 1.5,
                            height: 14,
                            background: 'var(--text)',
                          }}
                          title={`目标水平 ${g.target}`}
                        />
                      </div>
                      <div className="row small muted" style={{ justifyContent: 'space-between', marginTop: 2 }}>
                        <span>0</span>
                        <span>50</span>
                        <span>100</span>
                      </div>
                    </div>
                  )
                })}
                <div className="small muted" style={{ lineHeight: 1.6 }}>
                  竖线为目标水平，实心条为当前水平，刻度间隔 25 分。
                </div>
              </div>
            )}
          </Panel>

          <Panel title="计划任务" desc="每完成一次学习即可上报进度，系统自动折算总进度" flush>
            <div style={{ padding: '8px 16px 16px' }}>
              {reportError ? (
                <div style={{ color: 'var(--negative)', fontSize: 13, marginBottom: 10 }} role="alert">
                  {reportError}
                </div>
              ) : null}
              {tasks.length === 0 ? (
                <Empty>计划中还没有课程任务。</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>课程</th>
                      <th>状态</th>
                      <th style={{ width: 170 }}>进度</th>
                      <th className="num">截止</th>
                      <th style={{ textAlign: 'right' }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tasks.map((t) => {
                      const done = ['completed', 'done'].includes(t.status.toLowerCase())
                      return (
                        <tr key={t.id}>
                          <td>
                            <div className="table__primary">{t.course_title}</div>
                            {t.exam_required ? <div className="table__sub">含考核节点</div> : null}
                          </td>
                          <td>
                            <Pill tone={statusTone(t.status)}>{TASK_STATUS[t.status] ?? t.status}</Pill>
                          </td>
                          <td>
                            <div className="row" style={{ gap: 10 }}>
                              <div className="track" style={{ flex: 1 }}>
                                <div
                                  className="track__fill"
                                  style={{ width: `${Math.max(0, Math.min(100, t.progress))}%` }}
                                />
                              </div>
                              <span className="num small" style={{ width: 34, textAlign: 'right' }}>
                                {t.progress}%
                              </span>
                            </div>
                          </td>
                          <td className="num small">{fmtDate(t.deadline)}</td>
                          <td style={{ textAlign: 'right' }}>
                            <button
                              className="btn btn--sm"
                              disabled={done || reportingId === t.id}
                              onClick={() => void reportProgress(t.id, t.progress)}
                            >
                              {reportingId === t.id ? '上报中…' : done ? '已完成' : '上报进度'}
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </Panel>
        </div>

        <div className="stack">
          <Panel
            title="成长轨迹"
            desc="近 6 期能力提升趋势"
            action={
              <div className="segmented" role="tablist" aria-label="成长指标">
                {(['training', 'assessment', 'performance'] as Metric[]).map((m) => (
                  <button
                    key={m}
                    role="tab"
                    aria-selected={metric === m}
                    className={`segmented__item${metric === m ? ' segmented__item--active' : ''}`}
                    onClick={() => setMetric(m)}
                  >
                    {METRIC_LABEL[m]}
                  </button>
                ))}
              </div>
            }
          >
            {growthError ? (
              <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                <span>{growthError}</span>
                <button className="btn btn--sm" onClick={() => void load()}>
                  重试
                </button>
              </div>
            ) : (
              <Chart
                spec={{ type: 'line', x: 'period', y: 'value' }}
                data={chartData}
                height={240}
                emptyText="暂无成长轨迹数据"
              />
            )}
          </Panel>

          <Panel title="课程节点">
            <ul className="stack" style={{ gap: 0 }}>
              {tasks.length === 0 ? (
                <Empty>暂无节点</Empty>
              ) : (
                tasks.map((t, i) => (
                  <li
                    key={t.id}
                    style={{
                      display: 'flex',
                      gap: 10,
                      padding: '10px 0',
                      borderBottom: i === tasks.length - 1 ? '0' : '1px solid var(--rule)',
                    }}
                  >
                    <span className="num muted small" style={{ width: 20, flex: 'none' }}>
                      {String(i + 1).padStart(2, '0')}
                    </span>
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div className="row" style={{ justifyContent: 'space-between', gap: 8 }}>
                        <span className="small">{t.course_title}</span>
                        <button
                          className="btn btn--sm btn--ghost"
                          type="button"
                          onClick={() => void toggleCourse(t.course_id)}
                        >
                          {openCourse === t.course_id ? '收起' : '看课'}
                        </button>
                      </div>
                      <div className="small muted num" style={{ marginTop: 2 }}>
                        {t.progress}% · {fmtDate(t.deadline)}
                      </div>

                      {openCourse === t.course_id ? (
                        <div style={{ marginTop: 10, paddingLeft: 2 }}>
                          {courseLoading === t.course_id ? (
                            <div className="small muted">加载课程内容…</div>
                          ) : courseError ? (
                            <div className="small" style={{ color: 'var(--negative)' }}>
                              {courseError}
                            </div>
                          ) : (
                            <div className="stack" style={{ gap: 10 }}>
                              {(courseCache[t.course_id]?.chapters ?? []).map((c) => (
                                <div key={c.id} className="panel" style={{ padding: 12 }}>
                                  <div className="row" style={{ justifyContent: 'space-between', gap: 8 }}>
                                    <span className="small" style={{ fontWeight: 500 }}>
                                      {c.title}
                                    </span>
                                    <span className="small muted num">{c.duration_minutes} 分钟</span>
                                  </div>
                                  <div
                                    className="small"
                                    style={{ marginTop: 6, lineHeight: 1.75, whiteSpace: 'pre-wrap' }}
                                  >
                                    {c.content || '本章暂无正文（手工大纲课程，请由 HR 补充讲义后重新上传）。'}
                                  </div>
                                </div>
                              ))}
                              {(courseCache[t.course_id]?.chapters ?? []).length === 0 ? (
                                <div className="small muted">该课程还没有章节内容。</div>
                              ) : null}
                            </div>
                          )}
                        </div>
                      ) : null}
                    </div>
                  </li>
                ))
              )}
            </ul>
          </Panel>
        </div>
      </div>
    </>
  )
}
