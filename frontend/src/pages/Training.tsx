import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import { talentApi, trainingApi } from '../api/service'
import { SearchSelect } from '../components/SearchSelect'
import type { Course, LearningPlan, PageResult, Talent } from '../types'

const PLAN_STATUS: Record<string, string> = {
  active: '进行中',
  running: '进行中',
  pending: '未开始',
  not_started: '未开始',
  completed: '已完成',
  done: '已完成',
  paused: '已暂停',
  expired: '已过期',
}

const LEVEL_ZH: Record<string, string> = {
  beginner: '入门',
  intermediate: '进阶',
  advanced: '高阶',
  basic: '基础',
}

function toItems<T>(raw: PageResult<T> | T[]): T[] {
  return Array.isArray(raw) ? raw : (raw as PageResult<T>).items
}

function fmtDate(iso?: string): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** 能力缺口：按技能聚合的计划缺口 */
interface SkillGap {
  skill: string
  current: number
  target: number
  talent_name: string
  plan_id: number
}

function Overlay({
  title,
  desc,
  onClose,
  children,
  footer,
}: {
  title: string
  desc?: string
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
}) {
  return (
    <div
      role="presentation"
      onClick={onClose}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 60,
        padding: 24,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'color-mix(in srgb, var(--text) 30%, transparent)',
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="panel"
        onClick={(e) => e.stopPropagation()}
        style={{
          width: 560,
          maxWidth: '100%',
          maxHeight: '88vh',
          overflowY: 'auto',
          background: 'var(--surface)',
          boxShadow: '0 20px 48px color-mix(in srgb, var(--text) 18%, transparent)',
        }}
      >
        <div className="panel__head">
          <div>
            <div className="panel__title">{title}</div>
            {desc ? <div className="panel__desc">{desc}</div> : null}
          </div>
          <div className="panel__action">
            <button className="btn btn--ghost btn--sm" onClick={onClose}>
              关闭
            </button>
          </div>
        </div>
        <div className="panel__body">{children}</div>
        {footer ? (
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, padding: '0 16px 16px' }}>{footer}</div>
        ) : null}
      </div>
    </div>
  )
}

export default function Training() {
  const [tab, setTab] = useState<'plans' | 'courses' | 'gaps'>('plans')
  const [plans, setPlans] = useState<LearningPlan[]>([])
  const [courses, setCourses] = useState<Course[]>([])
  const [talents, setTalents] = useState<Talent[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const [genOpen, setGenOpen] = useState(false)
  const [genTalent, setGenTalent] = useState('')
  const [genFocus, setGenFocus] = useState('')
  const [genBusy, setGenBusy] = useState(false)
  const [genError, setGenError] = useState('')

  // 新建课程（手工大纲 / 上传讲义）
  const [courseOpen, setCourseOpen] = useState(false)
  const [courseForm, setCourseForm] = useState({
    title: '',
    category: 'professional',
    difficulty: 'intermediate',
    lecturer: '',
    duration_minutes: 60,
    objective: '',
    outline: '',
    resource_url: '',
  })
  const [courseFile, setCourseFile] = useState<File | null>(null)
  const [courseBusy, setCourseBusy] = useState(false)
  const [courseError, setCourseError] = useState('')

  // 手工建学习计划
  const [planOpen, setPlanOpen] = useState(false)
  const [planForm, setPlanForm] = useState<{ employee_ids: number[]; course_ids: number[]; end_date: string; title: string }>(
    { employee_ids: [], course_ids: [], end_date: '', title: '' },
  )
  const [planBusy, setPlanBusy] = useState(false)
  const [planError, setPlanError] = useState('')

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const [p, c, t] = await Promise.all([
        trainingApi.plans({ page_size: 50 }),
        trainingApi.courses({ page_size: 100 }),
        talentApi.list({ page_size: 200 }),
      ])
      setPlans(toItems(p))
      setCourses(toItems(c))
      setTalents(toItems(t))
      setState('ready')
    } catch (e) {
      setError(e instanceof Error ? e.message : '培训数据加载失败')
      setState('error')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const skillGaps = useMemo<SkillGap[]>(() => {
    const acc = new Map<string, SkillGap>()
    for (const p of plans) {
      for (const g of p.gaps ?? []) {
        const key = `${g.skill}-${p.id}`
        if (!acc.has(key)) {
          acc.set(key, {
            skill: g.skill,
            current: g.current,
            target: g.target,
            talent_name: p.talent_name,
            plan_id: p.id,
          })
        }
      }
    }
    return Array.from(acc.values()).sort((a, b) => b.target - b.current - (a.target - a.current))
  }, [plans])

  const openGenerate = () => {
    setGenTalent('')
    setGenFocus('')
    setGenError('')
    setGenOpen(true)
  }

  const openCourse = () => {
    setCourseForm({
      title: '',
      category: 'professional',
      difficulty: 'intermediate',
      lecturer: '',
      duration_minutes: 60,
      objective: '',
      outline: '',
      resource_url: '',
    })
    setCourseFile(null)
    setCourseError('')
    setCourseOpen(true)
  }

  const submitCourse = async () => {
    if (!courseForm.title.trim()) {
      setCourseError('请填写课程名称')
      return
    }
    if (!courseFile && !courseForm.outline.trim()) {
      setCourseError('请填写章节大纲，或上传一份讲义文档')
      return
    }
    setCourseBusy(true)
    setCourseError('')
    try {
      const form = new FormData()
      form.append('title', courseForm.title.trim())
      form.append('category', courseForm.category)
      form.append('difficulty', courseForm.difficulty)
      form.append('course_type', courseFile ? 'document' : 'video')
      form.append('lecturer', courseForm.lecturer)
      form.append('duration_minutes', String(courseForm.duration_minutes))
      form.append('objective', courseForm.objective)
      form.append('outline', courseForm.outline)
      form.append('resource_url', courseForm.resource_url)
      if (courseFile) form.append('file', courseFile)
      const res = await trainingApi.createCourse(form)
      setCourseOpen(false)
      setNotice(`课程「${res.title}」已创建，共 ${res.chapter_count} 章${res.source === 'upload' ? '（来自上传讲义）' : ''}。`)
      await load()
      setTab('courses')
    } catch (e) {
      setCourseError(e instanceof Error ? e.message : '课程创建失败')
    } finally {
      setCourseBusy(false)
    }
  }

  const openPlan = () => {
    setPlanForm({ employee_ids: [], course_ids: [], end_date: '', title: '' })
    setPlanError('')
    setPlanOpen(true)
  }

  const submitPlan = async () => {
    if (!planForm.employee_ids.length) {
      setPlanError('请至少选择一名人才')
      return
    }
    if (!planForm.course_ids.length) {
      setPlanError('请至少选择一门课程')
      return
    }
    setPlanBusy(true)
    setPlanError('')
    try {
      const plans = await trainingApi.createPlan({
        employee_ids: planForm.employee_ids,
        course_ids: planForm.course_ids,
        end_date: planForm.end_date || undefined,
        title: planForm.title || undefined,
      })
      setPlanOpen(false)
      setNotice(`已为 ${plans.length} 人创建学习计划，每人 ${planForm.course_ids.length} 门课程。`)
      await load()
      setTab('plans')
    } catch (e) {
      setPlanError(e instanceof Error ? e.message : '计划创建失败')
    } finally {
      setPlanBusy(false)
    }
  }

  const submitGenerate = async () => {
    if (!genTalent) {
      setGenError('请选择人才')
      return
    }
    setGenBusy(true)
    setGenError('')
    try {
      const plan = await trainingApi.generatePlan({
        talent_id: Number(genTalent),
        focus: genFocus || undefined,
      })
      setGenOpen(false)
      setNotice(`已为 ${plan.talent_name || '该人才'} 生成学习计划「${plan.title}」，共 ${plan.tasks?.length ?? 0} 门课程。`)
      await load()
      setTab('plans')
    } catch (e) {
      setGenError(e instanceof Error ? e.message : '方案生成失败')
    } finally {
      setGenBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title="智能培训"
        sub={
          state === 'ready'
            ? `学习计划 ${plans.length} 个 · 课程 ${courses.length} 门 · 能力缺口项 ${skillGaps.length} 条`
            : '按能力测评结果与岗位要求生成个性化学习方案'
        }
        actions={
          <>
            <button className="btn" onClick={() => void load()}>
              刷新
            </button>
            <button className="btn" onClick={openCourse}>
              新建课程
            </button>
            <button className="btn" onClick={openPlan}>
              建学习计划
            </button>
            <button className="btn btn--primary" onClick={openGenerate}>
              生成个性化方案
            </button>
          </>
        }
      />

      {notice ? (
        <div className="panel panel--raised" style={{ padding: '10px 14px', marginBottom: 16, fontSize: 13 }}>
          {notice}
        </div>
      ) : null}

      <div className="row" style={{ marginBottom: 16 }}>
        <div className="segmented" role="tablist" aria-label="培训视图">
          <button
            role="tab"
            aria-selected={tab === 'plans'}
            className={`segmented__item${tab === 'plans' ? ' segmented__item--active' : ''}`}
            onClick={() => setTab('plans')}
          >
            学习计划
          </button>
          <button
            role="tab"
            aria-selected={tab === 'courses'}
            className={`segmented__item${tab === 'courses' ? ' segmented__item--active' : ''}`}
            onClick={() => setTab('courses')}
          >
            课程库
          </button>
          <button
            role="tab"
            aria-selected={tab === 'gaps'}
            className={`segmented__item${tab === 'gaps' ? ' segmented__item--active' : ''}`}
            onClick={() => setTab('gaps')}
          >
            能力缺口
          </button>
        </div>
      </div>

      {state === 'loading' ? (
        <Panel title="培训数据">
          <Loading rows={5} />
        </Panel>
      ) : null}

      {state === 'error' ? (
        <Panel title="培训数据">
          <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 12, alignItems: 'center' }}>
            <span>{error || '加载失败'}</span>
            <button className="btn btn--sm" onClick={() => void load()}>
              重试
            </button>
          </div>
        </Panel>
      ) : null}

      {state === 'ready' && tab === 'plans' ? (
        <Panel title="学习计划" desc="由培训 Agent 依据能力短板生成，进度来自学习记录上报" flush>
          <div style={{ padding: '8px 16px 16px' }}>
            {plans.length === 0 ? (
              <Empty>还没有学习计划，使用「生成个性化方案」为人才排课。</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>人才</th>
                    <th>计划标题</th>
                    <th>周期</th>
                    <th style={{ width: 180 }}>进度</th>
                    <th>状态</th>
                    <th style={{ textAlign: 'right' }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {plans.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <div className="table__primary">{p.talent_name}</div>
                        <div className="table__sub">{p.dept_name}</div>
                      </td>
                      <td>
                        <div>{p.title}</div>
                        <div className="table__sub">{p.tasks?.length ?? 0} 门课程</div>
                      </td>
                      <td className="small">
                        {fmtDate(p.start_date)} – {fmtDate(p.end_date)}
                      </td>
                      <td>
                        <div className="row" style={{ gap: 10 }}>
                          <div className="track" style={{ flex: 1 }}>
                            <div className="track__fill" style={{ width: `${Math.max(0, Math.min(100, p.progress))}%` }} />
                          </div>
                          <span className="num small" style={{ width: 34, textAlign: 'right' }}>
                            {p.progress}%
                          </span>
                        </div>
                      </td>
                      <td>
                        <Pill tone={statusTone(p.status)}>{PLAN_STATUS[p.status] ?? p.status}</Pill>
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <Link className="btn btn--sm" to={`/training/plans/${p.id}`}>
                          查看
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Panel>
      ) : null}

      {state === 'ready' && tab === 'courses' ? (
        <>
          <div className="row" style={{ marginBottom: 12 }}>
            <div className="panel__title">课程库</div>
            <span className="muted small" style={{ marginLeft: 'auto' }}>
              共 {courses.length} 门课程，可按技能标签筛选
            </span>
          </div>
          {courses.length === 0 ? (
            <Empty>课程库为空，等待课程内容上线。</Empty>
          ) : (
            <div className="grid grid--3">
              {courses.map((c) => (
                <article key={c.id} className="panel" style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div className="row" style={{ justifyContent: 'space-between', gap: 8, alignItems: 'flex-start' }}>
                    <h3 style={{ fontSize: 14, fontWeight: 500, lineHeight: 1.4 }}>{c.title}</h3>
                    <Pill>{c.category}</Pill>
                  </div>
                  <div className="row small muted" style={{ gap: 10 }}>
                    <span>{c.provider}</span>
                    <span className="num">{c.duration_min} 分钟</span>
                    {c.level ? <span>{LEVEL_ZH[c.level] ?? c.level}</span> : null}
                  </div>
                  <p className="small muted" style={{ lineHeight: 1.6, flex: 1 }}>
                    {c.description || '暂无课程简介'}
                  </p>
                  <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
                    {(c.skills ?? []).map((s) => (
                      <span key={s} className="pill">
                        {s}
                      </span>
                    ))}
                  </div>
                </article>
              ))}
            </div>
          )}
        </>
      ) : null}

      {state === 'ready' && tab === 'gaps' ? (
        <Panel title="能力缺口" desc="按缺口幅度排序，来源为各学习计划的能力诊断" flush>
          <div style={{ padding: '8px 16px 16px' }}>
            {skillGaps.length === 0 ? (
              <Empty>当前计划没有记录能力缺口，生成计划后会自动诊断。</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>技能</th>
                    <th>人才</th>
                    <th style={{ width: 220 }}>当前 → 目标</th>
                    <th className="num">缺口</th>
                    <th style={{ textAlign: 'right' }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {skillGaps.map((g) => {
                    const gap = g.target - g.current
                    return (
                      <tr key={`${g.skill}-${g.plan_id}`}>
                        <td className="table__primary">{g.skill}</td>
                        <td>{g.talent_name}</td>
                        <td>
                          <div className="row" style={{ gap: 10 }}>
                            <span className="num small" style={{ width: 24, textAlign: 'right' }}>
                              {g.current}
                            </span>
                            <div className="track" style={{ flex: 1, position: 'relative' }}>
                              <div
                                className="track__fill"
                                style={{ width: `${Math.max(0, Math.min(100, g.current))}%` }}
                              />
                              <span
                                style={{
                                  position: 'absolute',
                                  top: -3,
                                  left: `${Math.max(0, Math.min(100, g.target))}%`,
                                  width: 1,
                                  height: 12,
                                  background: 'var(--text)',
                                }}
                                title={`目标 ${g.target}`}
                              />
                            </div>
                            <span className="num small muted" style={{ width: 24 }}>
                              {g.target}
                            </span>
                          </div>
                        </td>
                        <td className="num" style={{ color: gap > 0 ? 'var(--warning)' : 'var(--muted)' }}>
                          {gap > 0 ? `-${gap}` : '0'}
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <Link className="btn btn--sm btn--ghost" to={`/training/plans/${g.plan_id}`}>
                            查看计划
                          </Link>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            )}
          </div>
        </Panel>
      ) : null}

      {genOpen ? (
        <Overlay
          title="生成个性化培训方案"
          desc="依据测评短板与岗位要求，自动组合课程与考核节点"
          onClose={() => (genBusy ? undefined : setGenOpen(false))}
          footer={
            <>
              <button className="btn" onClick={() => setGenOpen(false)} disabled={genBusy}>
                取消
              </button>
              <button className="btn btn--primary" onClick={() => void submitGenerate()} disabled={genBusy}>
                {genBusy ? '生成中…' : '确认生成'}
              </button>
            </>
          }
        >
          <div className="stack" style={{ gap: 16 }}>
            <label className="field">
              <span className="field__label">培训对象</span>
              <SearchSelect
                value={genTalent}
                options={talents.map((t) => ({
                  value: String(t.id),
                  label: t.name,
                  hint: [t.dept_name, t.position_name, t.level].filter(Boolean).join(' · '),
                }))}
                onChange={setGenTalent}
                placeholder="输入姓名 / 部门 / 职级搜索"
                emptyText="没有匹配的人才"
                helper="系统会读取该人才最近一次测评报告与岗位能力模型"
              />
            </label>
            <label className="field">
              <span className="field__label">侧重方向（可选）</span>
              <input
                className="input"
                value={genFocus}
                onChange={(e) => setGenFocus(e.target.value)}
                placeholder="如 数据分析能力、跨部门协作、团队管理"
              />
            </label>
            {genError ? (
              <div style={{ color: 'var(--negative)', fontSize: 13 }} role="alert">
                {genError}
              </div>
            ) : null}
          </div>
        </Overlay>
      ) : null}

      {courseOpen ? (
        <Overlay
          title="新建课程"
          desc="手工填大纲，或上传一份讲义文档自动切章"
          onClose={() => (courseBusy ? undefined : setCourseOpen(false))}
          footer={
            <>
              <button className="btn btn--ghost" onClick={() => setCourseOpen(false)} disabled={courseBusy}>
                取消
              </button>
              <button className="btn btn--primary" onClick={() => void submitCourse()} disabled={courseBusy}>
                {courseBusy ? '创建中…' : '创建课程'}
              </button>
            </>
          }
        >
          <div style={{ display: 'grid', gap: 12 }}>
            <label className="field">
              <span className="field__label">课程名称</span>
              <input
                className="input"
                value={courseForm.title}
                onChange={(e) => setCourseForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="如 数据治理基础入门"
              />
            </label>
            <div className="row" style={{ gap: 12 }}>
              <label className="field" style={{ flex: 1 }}>
                <span className="field__label">分类</span>
                <select
                  className="input"
                  value={courseForm.category}
                  onChange={(e) => setCourseForm((f) => ({ ...f, category: e.target.value }))}
                >
                  <option value="professional">专业能力</option>
                  <option value="management">管理能力</option>
                  <option value="digital">数字化</option>
                  <option value="general">通用</option>
                  <option value="compliance">合规</option>
                </select>
              </label>
              <label className="field" style={{ flex: 1 }}>
                <span className="field__label">难度</span>
                <select
                  className="input"
                  value={courseForm.difficulty}
                  onChange={(e) => setCourseForm((f) => ({ ...f, difficulty: e.target.value }))}
                >
                  <option value="beginner">入门</option>
                  <option value="intermediate">进阶</option>
                  <option value="advanced">高阶</option>
                  <option value="expert">专家</option>
                </select>
              </label>
              <label className="field" style={{ flex: 1 }}>
                <span className="field__label">时长（分钟）</span>
                <input
                  className="input"
                  type="number"
                  min={5}
                  value={courseForm.duration_minutes}
                  onChange={(e) =>
                    setCourseForm((f) => ({ ...f, duration_minutes: Math.max(5, Number(e.target.value) || 60) }))
                  }
                />
              </label>
            </div>
            <label className="field">
              <span className="field__label">讲师</span>
              <input
                className="input"
                value={courseForm.lecturer}
                onChange={(e) => setCourseForm((f) => ({ ...f, lecturer: e.target.value }))}
                placeholder="选填"
              />
            </label>
            <label className="field">
              <span className="field__label">学习目标</span>
              <input
                className="input"
                value={courseForm.objective}
                onChange={(e) => setCourseForm((f) => ({ ...f, objective: e.target.value }))}
                placeholder="选填，如 掌握数据治理的五个步骤"
              />
            </label>
            <label className="field">
              <span className="field__label">章节大纲（每行一章）</span>
              <textarea
                className="input"
                rows={4}
                value={courseForm.outline}
                onChange={(e) => setCourseForm((f) => ({ ...f, outline: e.target.value }))}
                placeholder={"第一章 数据资产盘点\n第二章 数据质量管控\n第三章 数据安全合规"}
              />
              <span className="field__hint">上传讲义时可不填，系统会按小标题自动切章</span>
            </label>
            <label className="field">
              <span className="field__label">视频/直播外链（选填）</span>
              <input
                className="input"
                value={courseForm.resource_url}
                onChange={(e) => setCourseForm((f) => ({ ...f, resource_url: e.target.value }))}
                placeholder="https://..."
              />
            </label>
            <label className="field">
              <span className="field__label">上传讲义（选填，docx / pdf / md / txt）</span>
              <input
                type="file"
                accept=".docx,.pdf,.md,.txt,.markdown"
                onChange={(e) => {
                  setCourseFile(e.target.files?.[0] ?? null)
                  setCourseError('')
                }}
                style={{ display: 'block', marginTop: 6, fontSize: 13 }}
              />
            </label>
            {courseError ? (
              <div style={{ color: 'var(--negative)', fontSize: 13 }} role="alert">
                {courseError}
              </div>
            ) : null}
          </div>
        </Overlay>
      ) : null}

      {planOpen ? (
        <Overlay
          title="建学习计划"
          desc="选课程 + 选人 + 定周期，每人各生成一份计划"
          onClose={() => (planBusy ? undefined : setPlanOpen(false))}
          footer={
            <>
              <button className="btn btn--ghost" onClick={() => setPlanOpen(false)} disabled={planBusy}>
                取消
              </button>
              <button className="btn btn--primary" onClick={() => void submitPlan()} disabled={planBusy}>
                {planBusy ? '创建中…' : '创建计划'}
              </button>
            </>
          }
        >
          <div style={{ display: 'grid', gap: 12 }}>
            <label className="field">
              <span className="field__label">计划名称（选填）</span>
              <input
                className="input"
                value={planForm.title}
                onChange={(e) => setPlanForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="留空则按「姓名 + 月份」自动生成"
              />
            </label>
            <label className="field">
              <span className="field__label">截止日期</span>
              <input
                className="input"
                type="date"
                value={planForm.end_date}
                onChange={(e) => setPlanForm((f) => ({ ...f, end_date: e.target.value }))}
              />
              <span className="field__hint">留空默认 60 天；各门课程的截止时间会在这个周期内依次排开</span>
            </label>
            <div className="field">
              <span className="field__label">选择课程（{planForm.course_ids.length}）</span>
              <div style={{ maxHeight: 180, overflowY: 'auto', border: '1px solid var(--rule)', borderRadius: 8 }}>
                {courses.map((c) => (
                  <label
                    key={c.id}
                    className="row"
                    style={{ height: 34, padding: '0 10px', cursor: 'pointer', fontSize: 13, borderBottom: '1px solid var(--rule)' }}
                  >
                    <input
                      type="checkbox"
                      checked={planForm.course_ids.includes(c.id)}
                      onChange={() =>
                        setPlanForm((f) => ({
                          ...f,
                          course_ids: f.course_ids.includes(c.id)
                            ? f.course_ids.filter((x) => x !== c.id)
                            : [...f.course_ids, c.id],
                        }))
                      }
                    />
                    <span>{c.title}</span>
                    <span className="muted small" style={{ marginLeft: 'auto' }}>
                      {c.duration_min ?? 0} 分钟
                    </span>
                  </label>
                ))}
              </div>
            </div>
            <div className="field">
              <span className="field__label">选择人才（{planForm.employee_ids.length}）</span>
              <div style={{ maxHeight: 180, overflowY: 'auto', border: '1px solid var(--rule)', borderRadius: 8 }}>
                {talents.map((t) => (
                  <label
                    key={t.id}
                    className="row"
                    style={{ height: 34, padding: '0 10px', cursor: 'pointer', fontSize: 13, borderBottom: '1px solid var(--rule)' }}
                  >
                    <input
                      type="checkbox"
                      checked={planForm.employee_ids.includes(t.id)}
                      onChange={() =>
                        setPlanForm((f) => ({
                          ...f,
                          employee_ids: f.employee_ids.includes(t.id)
                            ? f.employee_ids.filter((x) => x !== t.id)
                            : [...f.employee_ids, t.id],
                        }))
                      }
                    />
                    <span>{t.name}</span>
                    <span className="muted small" style={{ marginLeft: 'auto' }}>
                      {t.dept_name} · {t.level}
                    </span>
                  </label>
                ))}
              </div>
            </div>
            {planError ? (
              <div style={{ color: 'var(--negative)', fontSize: 13 }} role="alert">
                {planError}
              </div>
            ) : null}
          </div>
        </Overlay>
      ) : null}
    </>
  )
}
