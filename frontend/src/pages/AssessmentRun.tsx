import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import Chart from '../components/Chart'
import { assessmentApi } from '../api/service'
import type { Assessment, AssessmentReport, AssessmentTask, Question } from '../types'

const STATUS_ZH: Record<string, string> = {
  pending: '待作答',
  running: '作答中',
  submitted: '已提交',
  graded: '已评阅',
  completed: '已完成',
  expired: '已截止',
}

//: 交卷后的终态。后端用的是 submitted / reported，其余几个是历史数据里出现过的写法。
const DONE_STATUS = ['submitted', 'reported', 'graded', 'completed', 'finished', 'evaluated']
const isDone = (s: string) => DONE_STATUS.includes((s || '').toLowerCase())

function fmtClock(sec: number): string {
  const s = Math.max(0, Math.trunc(sec))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const r = s % 60
  const p = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${p(h)}:${p(m)}:${p(r)}` : `${p(m)}:${p(r)}`
}

function fmtDate(iso?: string): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

type AnswerMap = Record<number, string[]>

export default function AssessmentRun() {
  const { taskId = '' } = useParams()
  const [state, setState] = useState<'loading' | 'error' | 'answering' | 'report'>('loading')
  const [error, setError] = useState('')
  const [task, setTask] = useState<AssessmentTask | null>(null)
  const [assessment, setAssessment] = useState<Assessment | null>(null)
  const [questions, setQuestions] = useState<Question[]>([])
  const [report, setReport] = useState<AssessmentReport | null>(null)
  const [answers, setAnswers] = useState<AnswerMap>({})
  const [current, setCurrent] = useState(0)
  const [leftSec, setLeftSec] = useState(0)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [followup, setFollowup] = useState<AssessmentReport['followup']>(null)
  const autoSubmitted = useRef(false)

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const taskPage = await assessmentApi.tasks({ page_size: 200 })
      const list = Array.isArray(taskPage) ? taskPage : taskPage.items
      const found = list.find((t) => String(t.id) === String(taskId)) ?? null
      if (!found) {
        setError('未找到该测评任务，可能已被撤回或不属于当前账号。')
        setState('error')
        return
      }
      setTask(found)

      // 已交卷（reported 就是交卷后的终态）→ 展示报告
      if (isDone(found.status)) {
        try {
          const rep = await assessmentApi.report(found.id)
          setReport(rep)
          setFollowup(rep.followup ?? null)
          setState('report')
          return
        } catch (e) {
          setError(e instanceof Error ? e.message : '报告加载失败')
          setState('error')
          return
        }
      }

      // 没交卷就直接答题。不再「试一下能不能取到报告」——
      // 只要库里有一条脏报告，待作答的任务就会被顶进复盘页，员工没地方答题。
      // 带上 task_id：任务是千人千卷的，必须看自己那张卷子，而不是这个测评的
      // 第一份试卷（否则甲乙两人看到同一张卷）
      const detail = await assessmentApi.detail(found.assessment_id, found.id)
      setAssessment(detail.assessment)
      setQuestions(detail.questions ?? [])
      setLeftSec(Math.max(1, detail.assessment?.duration_min ?? 60) * 60)
      setCurrent(0)
      setState('answering')
    } catch (e) {
      setError(e instanceof Error ? e.message : '测评加载失败')
      setState('error')
    }
  }, [taskId])

  useEffect(() => {
    void load()
  }, [load])

  // 倒计时
  useEffect(() => {
    if (state !== 'answering') return
    const id = window.setInterval(() => setLeftSec((s) => (s > 0 ? s - 1 : 0)), 1000)
    return () => window.clearInterval(id)
  }, [state])

  const answeredCount = useMemo(
    () => questions.filter((q) => (answers[q.id] ?? []).length > 0).length,
    [questions, answers],
  )

  const submit = useCallback(
    async (auto = false) => {
      if (!task || submitting) return
      setSubmitting(true)
      setSubmitError('')
      try {
        const payload = questions.map((q) => ({
          question_id: q.id,
          answer: (answers[q.id] ?? []).join(','),
        }))
        const submitted = await assessmentApi.submit(task.id, payload)
        const rep = await assessmentApi.report(task.id)
        setReport(rep)
        setFollowup(submitted.followup ?? rep.followup ?? null)
        setState('report')
      } catch (e) {
        setSubmitError(e instanceof Error ? e.message : auto ? '超时提交失败，请手动重试' : '提交失败，请重试')
      } finally {
        setSubmitting(false)
      }
    },
    [task, questions, answers, submitting],
  )

  // 时间到自动提交
  useEffect(() => {
    if (state !== 'answering' || leftSec > 0 || autoSubmitted.current) return
    autoSubmitted.current = true
    void submit(true)
  }, [state, leftSec, submit])

  /** 简答题写入：answers 仍用 string[] 存，交卷时 join(',') 即可，无需改提交逻辑。 */
  const writeText = (q: Question, text: string) => {
    setAnswers((prev) => ({ ...prev, [q.id]: text ? [text] : [] }))
  }

  const choose = (q: Question, key: string) => {
    const multi = q.type.toLowerCase().includes('multi') || q.type === 'multiple'
    setAnswers((prev) => {
      const cur = prev[q.id] ?? []
      if (multi) {
        return { ...prev, [q.id]: cur.includes(key) ? cur.filter((k) => k !== key) : [...cur, key] }
      }
      return { ...prev, [q.id]: [key] }
    })
  }

  /* ---------------- 渲染 ---------------- */
  if (state === 'loading') {
    return (
      <>
        <PageHeader title="测评作答" sub="正在载入试卷与题目…" />
        <Panel title="试卷">
          <Loading rows={6} />
        </Panel>
      </>
    )
  }

  if (state === 'error') {
    return (
      <>
        <PageHeader
          title="测评作答"
          sub="作答与能力研判"
          actions={
            <button className="btn" onClick={() => void load()}>
              重试
            </button>
          }
        />
        <Panel title="加载失败">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, alignItems: 'center', padding: '12px 0' }}>
            <span style={{ color: 'var(--negative)' }}>{error || '测评加载失败，请稍后重试'}</span>
            <Link className="btn btn--sm" to="/assessments">
              返回测评中心
            </Link>
          </div>
        </Panel>
      </>
    )
  }

  if (state === 'report' && report) {
    const radarData = (report.radar ?? []).map((d) => ({
      dim: d.label,
      score: d.score,
      benchmark: d.benchmark,
    }))
    return (
      <>
        <PageHeader
          title={`${task?.assessment_name ?? '测评报告'} · ${report.talent_name}`}
          sub={
            <span>
              提交于 {fmtDate(task?.submitted_at)} · 报告由测评 Agent 依据作答画像生成 ·{' '}
              <Link to="/assessments" style={{ textDecoration: 'underline' }}>
                返回测评中心
              </Link>
            </span>
          }
          actions={
            <button className="btn" onClick={() => void load()}>
              刷新
            </button>
          }
        />

        {followup?.kind === 'learning_plan' ? (
          <Panel title="下一步：按短板补训">
            <p style={{ margin: '0 0 8px', lineHeight: 1.6 }}>{followup.purpose || followup.title}</p>
            {(followup.courses ?? []).length > 0 ? (
              <ul className="stack" style={{ gap: 6, margin: '0 0 10px' }}>
                {followup.courses?.map((c) => (
                  <li key={c.title} className="small">
                    {c.label ? `${c.label} · ` : ''}
                    {c.title}
                  </li>
                ))}
              </ul>
            ) : null}
            <p className="small muted" style={{ margin: '0 0 12px' }}>{followup.retest}</p>
            {followup.plan_id ? (
              <Link className="btn btn--primary btn--sm" to={`/training/plans/${followup.plan_id}`}>
                打开学习计划
              </Link>
            ) : null}
          </Panel>
        ) : null}
        {followup?.kind === 'blocked' ? (
          <Panel title="下一步没有接上">
            <p style={{ margin: 0, lineHeight: 1.6 }}>{followup.reason}</p>
          </Panel>
        ) : null}
        {followup?.kind === 'none' && followup.reason ? (
          <Panel title="本次不安排补训">
            <p style={{ margin: 0, lineHeight: 1.6 }}>{followup.reason}</p>
          </Panel>
        ) : null}

        <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) 380px', gap: 24 }}>
          <div className="stack">
            <Panel title="智能解读" desc="答案之外的判断：这份能力画像说明了什么">
              <div className="row" style={{ alignItems: 'flex-end', gap: 16, marginBottom: 8 }}>
                <div>
                  <div className="muted small">总分</div>
                  <div className="num" style={{ fontSize: 28, lineHeight: 1.1, fontWeight: 400 }}>
                    {report.total_score}
                    <span className="muted" style={{ fontSize: 13, marginLeft: 3 }}>
                      / 100
                    </span>
                  </div>
                </div>
                <Pill tone={report.total_score >= 80 ? 'positive' : report.total_score >= 60 ? 'info' : 'warning'}>
                  {report.level || (report.total_score >= 80 ? '优秀' : report.total_score >= 60 ? '达标' : '需提升')}
                </Pill>
              </div>
              <p style={{ fontSize: 13.5, lineHeight: 1.7, color: 'var(--text)' }}>{report.summary || '暂无研判小结'}</p>
            </Panel>

            <div className="grid grid--2">
              <Panel title="优势亮点">
                {(report.strengths ?? []).length === 0 ? (
                  <Empty>本次测评未识别出显著优势维度</Empty>
                ) : (
                  <ul className="stack" style={{ gap: 10 }}>
                    {report.strengths.map((s, i) => (
                      <li key={i} style={{ display: 'flex', gap: 8, fontSize: 13.5, lineHeight: 1.6 }}>
                        <span className="muted num" style={{ flex: 'none' }}>
                          {String(i + 1).padStart(2, '0')}
                        </span>
                        <span>{s}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
              <Panel title="能力短板">
                {(report.weaknesses ?? []).length === 0 ? (
                  <Empty>没有明显短板，保持当前节奏即可</Empty>
                ) : (
                  <ul className="stack" style={{ gap: 10 }}>
                    {report.weaknesses.map((s, i) => (
                      <li key={i} style={{ display: 'flex', gap: 8, fontSize: 13.5, lineHeight: 1.6 }}>
                        <span className="muted num" style={{ flex: 'none' }}>
                          {String(i + 1).padStart(2, '0')}
                        </span>
                        <span>{s}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            </div>

            <Panel title="培养建议" desc="可直接转化为学习计划的行动项">
              {(report.suggestions ?? []).length === 0 ? (
                <Empty>暂无建议</Empty>
              ) : (
                <ul className="stack" style={{ gap: 10 }}>
                  {report.suggestions.map((s, i) => (
                    <li
                      key={i}
                      style={{ display: 'flex', gap: 8, fontSize: 13.5, lineHeight: 1.6, paddingBottom: 10, borderBottom: i === report.suggestions.length - 1 ? '0' : '1px solid var(--rule)' }}
                    >
                      <span className="muted num" style={{ flex: 'none' }}>
                        {String(i + 1).padStart(2, '0')}
                      </span>
                      <span>{s}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <div className="stack">
            <Panel title="能力雷达" desc="与同岗位基准对比">
              <Chart
                spec={{ type: 'radar', x: 'dim', y: 'score' }}
                data={radarData}
                height={300}
                emptyText="本次测评没有维度数据"
              />
            </Panel>
            <Panel title="维度得分">
              {(report.radar ?? []).length === 0 ? (
                <Empty>暂无维度明细</Empty>
              ) : (
                <table className="table table--compact">
                  <thead>
                    <tr>
                      <th>维度</th>
                      <th className="num">得分</th>
                      <th className="num">基准</th>
                      <th className="num">差值</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.radar.map((d) => {
                      const diff = d.score - (d.benchmark ?? 0)
                      return (
                        <tr key={d.key || d.label}>
                          <td>{d.label}</td>
                          <td className="num">{d.score}</td>
                          <td className="num muted">{d.benchmark ?? '–'}</td>
                          <td
                            className="num"
                            style={{ color: diff >= 0 ? 'var(--positive)' : 'var(--negative)' }}
                          >
                            {diff > 0 ? `+${diff}` : diff}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </Panel>
          </div>
        </div>

        <Panel title="作答回顾" desc="逐题得分、参考答案与评分要点，交卷后可查看">
          {(report.question_review ?? []).length === 0 ? (
            <Empty>暂无逐题明细</Empty>
          ) : (
            <div className="stack" style={{ gap: 12 }}>
              {(report.question_review ?? []).map((q) => (
                <div
                  key={q.question_id}
                  style={{
                    borderLeft: `3px solid ${q.is_correct ? 'var(--positive)' : 'var(--negative)'}`,
                    paddingLeft: 12,
                  }}
                >
                  <div style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
                    <span className="muted num" style={{ flex: 'none' }}>
                      {String(q.index).padStart(2, '0')}
                    </span>
                    <span style={{ flex: 1, fontSize: 13.5, lineHeight: 1.6 }}>{q.stem}</span>
                    <span className="num" style={{ flex: 'none', fontSize: 13 }}>
                      {q.score}/{q.full_score}
                    </span>
                  </div>
                  <div className="small muted" style={{ marginTop: 6, lineHeight: 1.7 }}>
                    <div>我的作答：{q.user_answer || '（未作答）'}</div>
                    {q.correct_answer ? <div>参考答案：{q.correct_answer}</div> : null}
                    {q.analysis ? <div>评分要点：{q.analysis}</div> : null}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>
      </>
    )
  }

  /* ---------------- 作答态 ---------------- */
  const q = questions[current]
  const total = questions.length
  const selected = q ? answers[q.id] ?? [] : []
  const isMulti = q ? q.type.toLowerCase().includes('multi') || q.type === 'multiple' : false
  // 有选项才是选择题。上传的真题里大量是简答/作图题（question_type=subjective、options 为空），
  // 之前所有题一律按三选一（多选/判断/单选）出标签，简答题被显示成「单选题」，
  // 又把选项列表渲染成空 —— 结果就是「没有答题区域，无法作答」。
  const hasOptions = (q?.options ?? []).length > 0
  const qType = (q?.type || '').toLowerCase()
  const isJudge = qType === 'judge'
  const isText = !!q && !hasOptions && !isJudge
  const typeLabel = isMulti
    ? '多选题'
    : isJudge
      ? '判断题'
      : isText
        ? '简答题'
        : '单选题'

  return (
    <>
      <PageHeader
        title={assessment?.name ?? task?.assessment_name ?? '测评作答'}
        sub={
          <span>
            {task?.talent_name} · {task?.dept_name} · 截止 {fmtDate(task?.deadline)} ·{' '}
            <Link to="/assessments" style={{ textDecoration: 'underline' }}>
              返回测评中心
            </Link>
          </span>
        }
        actions={
          <div className="row" style={{ gap: 16 }}>
            <div style={{ textAlign: 'right' }}>
              <div className="muted small">剩余时间</div>
              <div
                className="num mono"
                style={{ fontSize: 18, color: leftSec <= 300 ? 'var(--negative)' : 'var(--text)' }}
              >
                {fmtClock(leftSec)}
              </div>
            </div>
          </div>
        }
      />

      {submitError ? (
        <div className="panel panel--raised" style={{ padding: '10px 14px', marginBottom: 16, fontSize: 13, color: 'var(--negative)' }}>
          {submitError}
        </div>
      ) : null}

      {total === 0 ? (
        <Panel title="题目">
          <Empty>这份试卷还没有题目，请联系测评管理员。</Empty>
        </Panel>
      ) : (
        <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) 260px', gap: 24 }}>
          <div className="stack">
            <div className="row" style={{ gap: 12 }}>
              <div className="muted small num">
                第 {current + 1} / {total} 题
              </div>
              <div className="track" style={{ flex: 1, maxWidth: 260 }}>
                <div
                  className="track__fill"
                  style={{ width: `${Math.round(((current + 1) / total) * 100)}%` }}
                />
              </div>
              <div className="muted small num" style={{ marginLeft: 'auto' }}>
                已作答 {answeredCount} / {total}
              </div>
            </div>

            <Panel>
              <div className="row" style={{ marginBottom: 14, gap: 8 }}>
                <Pill tone="info">
                  {typeLabel}
                </Pill>
                <span className="muted small">{q?.dimension ? `考察维度：${q.dimension}` : ''}</span>
                {q?.difficulty ? <span className="muted small">难度 {q.difficulty}</span> : null}
              </div>

              <div style={{ fontSize: 16, lineHeight: 1.7, marginBottom: 20 }}>
                <span className="muted num" style={{ marginRight: 6 }}>
                  {String(current + 1).padStart(2, '0')}.
                </span>
                {q?.stem}
              </div>

              <ul className="stack" style={{ gap: 8 }}>
                {(q?.options ?? []).map((opt) => {
                  const on = selected.includes(opt.key)
                  return (
                    <li key={opt.key}>
                      <button
                        onClick={() => q && choose(q, opt.key)}
                        style={{
                          width: '100%',
                          minHeight: 44,
                          display: 'flex',
                          alignItems: 'center',
                          gap: 12,
                          padding: '10px 14px',
                          textAlign: 'left',
                          font: 'inherit',
                          fontSize: 13.5,
                          lineHeight: 1.5,
                          cursor: 'pointer',
                          background: on ? 'var(--raised)' : 'var(--surface)',
                          border: `1px solid ${on ? 'var(--text)' : 'var(--control)'}`,
                          borderRadius: 'var(--radius-control)',
                          transition: 'background-color 120ms ease, border-color 120ms ease',
                        }}
                        aria-pressed={on}
                      >
                        <span
                          className="mono"
                          style={{
                            flex: 'none',
                            width: 22,
                            height: 22,
                            display: 'inline-flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            borderRadius: isMulti ? 3 : 'var(--radius-control)',
                            border: `1px solid ${on ? 'var(--text)' : 'var(--control)'}`,
                            fontSize: 11.5,
                            color: on ? 'var(--text)' : 'var(--muted)',
                          }}
                        >
                          {opt.key}
                        </span>
                        <span>{opt.text}</span>
                      </button>
                    </li>
                  )
                })}
              </ul>

              {isText ? (
                <div className="field" style={{ marginTop: 4 }}>
                  <textarea
                    className="input"
                    rows={8}
                    placeholder="在下方作答（简答/作图说明均可，作图题请描述关键步骤与连线关系）"
                    value={selected[0] ?? ''}
                    onChange={(e) => q && writeText(q, e.target.value)}
                    style={{ width: '100%', resize: 'vertical', lineHeight: 1.75, fontSize: 13.5 }}
                  />
                  <span className="field__hint">已输入 {String(selected[0] ?? '').length} 字，切题自动保存</span>
                </div>
              ) : null}

              {!hasOptions && isJudge ? (
                <div className="row" style={{ gap: 8 }}>
                  {['对', '错'].map((k) => (
                    <button
                      key={k}
                      className="btn"
                      onClick={() => q && choose(q, k)}
                      style={{
                        minWidth: 96,
                        background: selected.includes(k) ? 'var(--raised)' : 'var(--surface)',
                        border: `1px solid ${selected.includes(k) ? 'var(--text)' : 'var(--control)'}`,
                      }}
                      aria-pressed={selected.includes(k)}
                    >
                      {k}
                    </button>
                  ))}
                </div>
              ) : null}

              <div className="row" style={{ marginTop: 24, gap: 8 }}>
                <button className="btn" onClick={() => setCurrent((i) => Math.max(0, i - 1))} disabled={current === 0}>
                  上一题
                </button>
                {current < total - 1 ? (
                  <button className="btn btn--primary" onClick={() => setCurrent((i) => Math.min(total - 1, i + 1))}>
                    下一题
                  </button>
                ) : (
                  <button className="btn btn--primary" onClick={() => void submit()} disabled={submitting}>
                    {submitting ? '提交中…' : '提交试卷'}
                  </button>
                )}
                <div className="muted small" style={{ marginLeft: 'auto' }}>
                  {isMulti
                    ? '多选题：可选择多个选项'
                    : isText
                      ? '简答题：作答内容会随交卷一起提交'
                      : isJudge
                        ? '判断题：选择对或错'
                        : '单选题：选择后自动记录'}
                </div>
              </div>
            </Panel>
          </div>

          <div className="stack">
            <Panel title="题号导航" desc={`已作答 ${answeredCount} / ${total}`}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: 6 }}>
                {questions.map((item, i) => {
                  const done = (answers[item.id] ?? []).length > 0
                  const active = i === current
                  return (
                    <button
                      key={item.id}
                      onClick={() => setCurrent(i)}
                      className="num"
                      aria-label={`第 ${i + 1} 题${done ? '，已作答' : ''}`}
                      aria-current={active ? 'step' : undefined}
                      style={{
                        height: 32,
                        fontSize: 12.5,
                        cursor: 'pointer',
                        borderRadius: 'var(--radius-control)',
                        border: `1px solid ${active ? 'var(--text)' : 'var(--control)'}`,
                        background: active ? 'var(--active)' : done ? 'var(--raised)' : 'var(--surface)',
                        color: active ? 'var(--text)' : 'var(--muted)',
                      }}
                    >
                      {i + 1}
                    </button>
                  )
                })}
              </div>
              <div className="row" style={{ marginTop: 16, gap: 14 }}>
                <span className="row small muted" style={{ gap: 6 }}>
                  <span className="dot" style={{ background: 'var(--control)' }} />
                  未作答
                </span>
                <span className="row small muted" style={{ gap: 6 }}>
                  <span className="dot" style={{ background: 'var(--muted)' }} />
                  已作答
                </span>
              </div>
              <button
                className="btn btn--primary"
                style={{ width: '100%', marginTop: 16 }}
                onClick={() => void submit()}
                disabled={submitting}
              >
                {submitting ? '提交中…' : '提交并生成报告'}
              </button>
              {answeredCount < total ? (
                <div className="small muted" style={{ marginTop: 8 }}>
                  还有 {total - answeredCount} 题未作答，未作答按 0 分计。
                </div>
              ) : null}
            </Panel>

            <Panel title="作答说明">
              <div className="small muted" style={{ lineHeight: 1.7 }}>
                提交后由测评 Agent 生成能力研判报告，报告包含能力雷达、优势、短板与培养建议；同一份试卷只允许提交一次。
              </div>
              {task ? (
                <div className="row small" style={{ marginTop: 12, justifyContent: 'space-between' }}>
                  <span className="muted">任务状态</span>
                  <Pill tone={statusTone(task.status)}>{STATUS_ZH[task.status] ?? task.status}</Pill>
                </div>
              ) : null}
            </Panel>
          </div>
        </div>
      )}
    </>
  )
}
