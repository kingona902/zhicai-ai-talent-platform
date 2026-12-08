import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import Chart, { multiLineOption } from '../components/Chart'
import { Empty, Loading, PageHeader, Pill, statusTone } from '../components/ui'
import { IconArrowRight, IconClipboard, IconDownload, IconRefresh, IconSpark } from '../components/icons'
import { assessmentApi, talentApi, trainingApi, orgApi } from '../api/service'
import { ApiError } from '../api/client'
import type {
  AssessmentTask,
  Citation,
  Department,
  GrowthPoint,
  Position,
  Talent,
  TalentProfile,
  TalentTag,
} from '../types'
import { SearchSelect } from '../components/SearchSelect'
import './TalentDetail.css'

const LEVEL_SUGGESTIONS = ['P4', 'P5', 'P6', 'P7', 'P8', 'M1', 'M2', 'M3', 'T3', 'T4', 'T5']

/** 后端学历枚举 → 中文（与 backend/app/models/mixins.py Education 对齐） */
const EDU_OPTIONS: { code: string; label: string }[] = [
  { code: 'doctor', label: '博士' },
  { code: 'master', label: '硕士' },
  { code: 'bachelor', label: '本科' },
  { code: 'college', label: '大专' },
  { code: 'high_school', label: '高中及以下' },
  { code: 'other', label: '其他' },
]

/** 修正画像表单：文本留空=清空，数字/日期留空=不修改（与 PUT 契约的 exclude_none 语义一致） */
interface EditForm {
  name: string
  gender: string
  age: string
  phone: string
  email: string
  education: string
  school: string
  major: string
  work_years: string
  company_years: string
  hire_date: string
  skills: string
  tags: string
  summary: string
}

function splitList(v: string): string[] {
  return v
    .split(/[，,、;；\n]+/)
    .map((s) => s.trim())
    .filter(Boolean)
}

type TabKey = 'profile' | 'assessments' | 'training' | 'qa'

const TABS: { key: TabKey; label: string }[] = [
  { key: 'profile', label: '数字画像' },
  { key: 'assessments', label: '测评记录' },
  { key: 'training', label: '培训轨迹' },
  { key: 'qa', label: 'RAG 问答' },
]

const TAG_CATEGORY_LABEL: Record<string, string> = {
  skill: '专业技能',
  competency: '通用能力',
  potential: '发展潜力',
  personality: '性格特质',
  experience: '经历特征',
  performance: '绩效表现',
}

const TASK_STATUS_LABEL: Record<string, string> = {
  pending: '待作答',
  assigned: '待作答',
  in_progress: '作答中',
  submitted: '已交卷',
  completed: '已完成',
  scored: '已出分',
  expired: '已过期',
  failed: '未通过',
}

function tagCategoryLabel(c: string): string {
  return TAG_CATEGORY_LABEL[c] ?? c
}

function fmtDate(s?: string): string {
  if (!s) return '–'
  return s.replace('T', ' ').slice(0, 16)
}

function initials(name?: string): string {
  return (name || '人').slice(0, 1)
}

function score10(v?: number): string {
  if (v === undefined || v === null || Number.isNaN(v)) return '–'
  return Number(v).toFixed(1)
}

/** 从画像生成一份可下载的纯文本摘要（后端暂无档案下载接口） */
function buildArchiveText(talent: Talent, profile: TalentProfile | null): string {
  const lines: string[] = []
  lines.push(`智才 · 人才数字档案`)
  lines.push(`生成时间：${new Date().toLocaleString('zh-CN')}`)
  lines.push('')
  lines.push(`姓名：${talent.name}`)
  lines.push(`工号：${talent.employee_no || '–'}`)
  lines.push(`部门：${talent.dept_name || '–'}`)
  lines.push(`岗位：${talent.position_name || '–'}`)
  lines.push(`职级：${talent.level || '–'}`)
  lines.push(`学历：${talent.education || '–'}`)
  lines.push(`司龄：${talent.tenure_years ?? '–'} 年`)
  lines.push('')
  if (profile) {
    lines.push(`综合得分：${profile.overall_score}`)
    lines.push(`潜力评级：${profile.potential}`)
    lines.push('')
    lines.push('【能力维度】')
    for (const d of profile.radar) lines.push(`${d.label}：${d.score}（同岗位基准 ${d.benchmark}）`)
    lines.push('')
    lines.push('【优势亮点】')
    for (const h of profile.highlights) lines.push(`- ${h}`)
    lines.push('')
    lines.push('【潜在风险】')
    for (const r of profile.risks) lines.push(`- ${r}`)
    lines.push('')
    lines.push('【适配岗位】')
    for (const f of profile.fit_positions) lines.push(`${f.name}：${f.score}`)
    lines.push('')
    lines.push('【AI 研判】')
    lines.push(profile.summary)
  }
  return lines.join('\n')
}

export default function TalentDetail() {
  const { id } = useParams<{ id: string }>()
  const nav = useNavigate()

  const [talent, setTalent] = useState<Talent | null>(null)
  const [profile, setProfile] = useState<TalentProfile | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [tab, setTab] = useState<TabKey>('profile')

  const [tasks, setTasks] = useState<AssessmentTask[]>([])
  const [tasksLoading, setTasksLoading] = useState(false)
  const [tasksError, setTasksError] = useState('')
  const [tasksLoaded, setTasksLoaded] = useState(false)

  const [growth, setGrowth] = useState<GrowthPoint[]>([])
  const [growthLoading, setGrowthLoading] = useState(false)
  const [growthError, setGrowthError] = useState('')
  const [growthLoaded, setGrowthLoaded] = useState(false)

  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState('')
  const [citations, setCitations] = useState<Citation[]>([])
  const [qaLoading, setQaLoading] = useState(false)
  const [qaError, setQaError] = useState('')
  const [qaAsked, setQaAsked] = useState(false)

  const [refreshing, setRefreshing] = useState(false)

  /* ---------- 定岗调整（部门 / 岗位 / 职级，含升降级） ---------- */
  const [assignOpen, setAssignOpen] = useState(false)
  const [depts, setDepts] = useState<Department[]>([])
  const [positions, setPositions] = useState<Position[]>([])
  const [assignDeptId, setAssignDeptId] = useState('')
  const [assignPositionId, setAssignPositionId] = useState('')
  const [assignLevel, setAssignLevel] = useState('')
  const [assignSaving, setAssignSaving] = useState(false)
  const [assignMsg, setAssignMsg] = useState('')

  const openAssign = async () => {
    if (!talent) return
    setAssignDeptId(talent.dept_id ? String(talent.dept_id) : '')
    setAssignPositionId(talent.position_id ? String(talent.position_id) : '')
    setAssignLevel(talent.level || '')
    setAssignMsg('')
    setAssignOpen(true)
    if (depts.length === 0) {
      try {
        const [d, p] = await Promise.all([orgApi.departments(), orgApi.positions()])
        setDepts(d)
        setPositions(p)
      } catch (e) {
        setAssignMsg(e instanceof ApiError ? e.message : '组织架构加载失败，暂时无法调整定岗。')
      }
    }
  }

  const saveAssign = async () => {
    if (!talent) return
    setAssignSaving(true)
    setAssignMsg('')
    try {
      const updated = await talentApi.update(talent.id, {
        dept_id: assignDeptId ? Number(assignDeptId) : null,
        position_id: assignPositionId ? Number(assignPositionId) : null,
        level: assignLevel.trim() || null,
      })
      setTalent(updated)
      setAssignMsg('已保存')
      setAssignOpen(false)
    } catch (e) {
      setAssignMsg(e instanceof ApiError ? e.message : '保存失败，请稍后重试。')
    } finally {
      setAssignSaving(false)
    }
  }

  /* ---------- 修正画像（AI 解析错了就人工改） ---------- */
  const [editOpen, setEditOpen] = useState(false)
  const [editSaving, setEditSaving] = useState(false)
  const [editMsg, setEditMsg] = useState('')
  const [form, setForm] = useState<EditForm>({
    name: '', gender: '', age: '', phone: '', email: '',
    education: 'bachelor', school: '', major: '',
    work_years: '', company_years: '', hire_date: '',
    skills: '', tags: '', summary: '',
  })

  const openEdit = () => {
    if (!talent) return
    setForm({
      name: talent.name || '',
      gender: talent.gender || '',
      age: talent.age ? String(talent.age) : '',
      phone: talent.phone || '',
      email: talent.email || '',
      education: talent.education || 'bachelor',
      school: talent.school || '',
      major: talent.major || '',
      work_years: talent.work_years ? String(talent.work_years) : '',
      company_years: talent.tenure_years ? String(talent.tenure_years) : '',
      hire_date: (talent.hire_date || '').slice(0, 10),
      skills: (talent.skills || []).join('，'),
      tags: (talent.tags || []).map((t) => t.name).join('，'),
      summary: talent.summary || '',
    })
    setEditMsg('')
    setEditOpen(true)
  }

  const saveEdit = async () => {
    if (!talent) return
    const name = form.name.trim()
    if (!name) {
      setEditMsg('姓名不能为空。')
      return
    }
    setEditSaving(true)
    setEditMsg('')
    try {
      const payload: Record<string, unknown> = {
        name,
        gender: form.gender,
        education: form.education,
        // 文本字段：留空即清空（把解析错的院校/专业/联系方式抹掉）
        phone: form.phone.trim(),
        email: form.email.trim(),
        school: form.school.trim(),
        major: form.major.trim(),
        summary: form.summary.trim(),
        // 列表字段：空数组 = 清空（标签删干净，旧关联同步摘除）
        skills: splitList(form.skills),
        tags: splitList(form.tags),
      }
      // 数字/日期：留空 = 不修改（后端 exclude_none，传 null 是「保持原值」）
      if (form.age.trim()) payload.age = Number(form.age)
      if (form.work_years.trim()) payload.work_years = Number(form.work_years)
      if (form.company_years.trim()) payload.company_years = Number(form.company_years)
      if (form.hire_date) payload.hire_date = form.hire_date
      const updated = await talentApi.update(talent.id, payload)
      setTalent(updated)
      setEditOpen(false)
      // 雷达是从档案字段算出来的：保存后自动重算，否则还挂着旧数据算出来的分
      void refreshProfile()
    } catch (e) {
      setEditMsg(e instanceof ApiError ? e.message : '保存失败，请稍后重试。')
    } finally {
      setEditSaving(false)
    }
  }

  const load = useCallback(async () => {
    if (!id) return
    setLoading(true)
    setError('')
    try {
      const detail = await talentApi.detail(id)
      setTalent(detail)
      try {
        const p = await talentApi.profile(id)
        setProfile(p)
      } catch {
        setProfile(null)
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '人才档案加载失败，请稍后重试。')
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    void load()
  }, [load])

  /* ---------- 测评记录 ---------- */
  const loadTasks = useCallback(async () => {
    if (!id) return
    setTasksLoading(true)
    setTasksError('')
    try {
      const res = await assessmentApi.tasks({ talent_id: id, page: 1, page_size: 20 })
      setTasks(res.items ?? [])
    } catch (e) {
      setTasksError(e instanceof ApiError ? e.message : '测评任务加载失败。')
    } finally {
      setTasksLoading(false)
      setTasksLoaded(true)
    }
  }, [id])

  /* ---------- 培训轨迹 ---------- */
  const loadGrowth = useCallback(async () => {
    if (!id) return
    setGrowthLoading(true)
    setGrowthError('')
    try {
      const res = await trainingApi.growth(id)
      setGrowth(res ?? [])
    } catch (e) {
      setGrowthError(e instanceof ApiError ? e.message : '成长轨迹加载失败。')
    } finally {
      setGrowthLoading(false)
      setGrowthLoaded(true)
    }
  }, [id])

  useEffect(() => {
    // 每次切到对应 tab 时按需拉取，失败后可点重试
    if (tab === 'assessments' && !tasksLoaded) void loadTasks()
    if (tab === 'training' && !growthLoaded) void loadGrowth()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab])

  /* ---------- 动作 ---------- */
  const refreshProfile = async () => {
    if (!id || refreshing) return
    setRefreshing(true)
    try {
      const p = await talentApi.refreshProfile(id)
      setProfile(p)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '画像更新失败，请稍后重试。')
    } finally {
      setRefreshing(false)
    }
  }

  const downloadArchive = () => {
    if (!talent) return
    const blob = new Blob([buildArchiveText(talent, profile)], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${talent.name}-${talent.employee_no || talent.id}-数字档案.txt`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  const ask = async () => {
    const q = question.trim()
    if (!id || !q || qaLoading) return
    setQaLoading(true)
    setQaError('')
    setQaAsked(true)
    try {
      const res = await talentApi.qa(id, q)
      setAnswer(res.answer || '')
      setCitations(res.citations ?? [])
    } catch (e) {
      setQaError(e instanceof ApiError ? e.message : '问答服务暂时不可用，请稍后重试。')
      setAnswer('')
      setCitations([])
    } finally {
      setQaLoading(false)
    }
  }

  /* ---------- 雷达数据 ---------- */
  const radarData = useMemo<Record<string, unknown>[]>(() => {
    if (!profile) return []
    return profile.radar.map((d) => ({ name: d.label, value: d.score, benchmark: d.benchmark }))
  }, [profile])

  /* ---------- 培训轨迹：三条曲线 ---------- */
  const growthOption = useMemo(() => {
    if (growth.length === 0) return undefined
    const read = (name: string) => {
      if (typeof window === 'undefined') return undefined
      return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || undefined
    }
    return multiLineOption(
      growth.map((g) => g.period),
      [
        { name: '测评得分', data: growth.map((g) => g.assessment), color: read('--chart-1') },
        { name: '培训完成度', data: growth.map((g) => g.training), color: read('--chart-2') },
        { name: '绩效指数', data: growth.map((g) => g.performance), color: read('--chart-3') },
      ],
    )
  }, [growth])

  /* ---------- 标签分组 ---------- */
  const groupedTags = useMemo(() => {
    const map = new Map<string, TalentTag[]>()
    for (const t of profile?.tags ?? []) {
      const arr = map.get(t.category) ?? []
      arr.push(t)
      map.set(t.category, arr)
    }
    return Array.from(map.entries())
  }, [profile])

  if (loading) {
    return (
      <>
        <PageHeader title="人才数字画像" sub="正在载入档案与能力维度。" />
        <div className="talent-detail__skeleton">
          <Loading rows={6} />
        </div>
      </>
    )
  }

  if (error && !talent) {
    return (
      <>
        <PageHeader title="人才数字画像" sub="能力维度、测评与成长轨迹的一页汇总。" />
        <div className="talent-detail__error">
          <div className="talent-detail__error-title">档案没有加载成功</div>
          <div className="talent-detail__error-text">{error}</div>
          <div className="row">
            <button className="btn btn--primary" onClick={() => void load()} type="button">
              <IconRefresh />
              重新加载
            </button>
            <Link className="btn" to="/talents">
              返回人才档案
            </Link>
          </div>
        </div>
      </>
    )
  }

  if (!talent) return null

  return (
    <>
      {/* 对象头 */}
      <div className="talent-hero">
        <div className="avatar avatar--lg talent-hero__avatar">{initials(talent.name)}</div>
        <div className="talent-hero__main">
          <div className="talent-hero__name-row">
            <h1 className="talent-hero__name">{talent.name}</h1>
            <span className="talent-hero__no mono">{talent.employee_no || '–'}</span>
            <Pill tone={statusTone(talent.status)}>{talent.status === 'active' ? '在职' : talent.status}</Pill>
          </div>
          <div className="talent-hero__meta">
            {[talent.dept_name, talent.position_name, talent.level].filter(Boolean).join(' · ') || '–'}
            <span className="talent-hero__sep" aria-hidden="true">
              |
            </span>
            {talent.education || '–'}
            <span className="talent-hero__sep" aria-hidden="true">
              |
            </span>
            司龄 <span className="num">{talent.tenure_years?.toFixed(1) ?? '–'}</span> 年
            <span className="talent-hero__sep" aria-hidden="true">
              |
            </span>
            入职 <span className="num">{fmtDate(talent.hire_date)}</span>
          </div>
        </div>
        <div className="talent-hero__actions">
          <button className="btn btn--sm" onClick={() => void openEdit()} type="button">
            修正画像
          </button>
          <button className="btn btn--sm" onClick={() => void openAssign()} type="button">
            调整定岗
          </button>
          <button className="btn btn--sm" onClick={() => void refreshProfile()} disabled={refreshing} type="button">
            <IconSpark />
            {refreshing ? '更新中…' : '更新画像'}
          </button>
          <button className="btn btn--sm" onClick={downloadArchive} type="button">
            <IconDownload />
            下载档案
          </button>
          <button className="btn btn--primary btn--sm" onClick={() => nav('/assessments')} type="button">
            <IconClipboard />
            发起测评
          </button>
        </div>
      </div>

      {assignOpen ? (
        <div className="talent-assign" role="group" aria-label="调整定岗">
          <div className="talent-assign__row">
            <div className="field">
              <span className="field__label">部门</span>
              <SearchSelect
                value={assignDeptId}
                options={depts.map((d) => ({ value: String(d.id), label: d.name, hint: d.short_name }))}
                onChange={(v) => {
                  setAssignDeptId(v)
                  setAssignPositionId('')
                }}
                placeholder="输入部门名称搜索"
                emptyText="没有匹配的部门"
              />
            </div>
            <div className="field">
              <span className="field__label">岗位</span>
              <SearchSelect
                value={assignPositionId}
                options={positions
                  .filter((p) => !assignDeptId || String(p.dept_id ?? '') === assignDeptId)
                  .map((p) => ({
                    value: String(p.id),
                    label: p.name,
                    hint: assignDeptId ? p.job_family : p.dept_name,
                  }))}
                onChange={setAssignPositionId}
                placeholder={assignDeptId ? '输入岗位名称搜索' : '先选部门，或直接搜索全部岗位'}
                emptyText="没有匹配的岗位"
              />
            </div>
            <div className="field">
              <span className="field__label">职级（升降级改这里）</span>
              <input
                className="input"
                list="assign-level-list"
                value={assignLevel}
                onChange={(e) => setAssignLevel(e.target.value)}
                placeholder="如 P6"
              />
              <datalist id="assign-level-list">
                {LEVEL_SUGGESTIONS.map((l) => (
                  <option key={l} value={l} />
                ))}
              </datalist>
            </div>
          </div>
          <div className="talent-assign__foot">
            <button className="btn btn--primary btn--sm" onClick={() => void saveAssign()} disabled={assignSaving} type="button">
              {assignSaving ? '保存中…' : '保存'}
            </button>
            <button className="btn btn--sm" onClick={() => setAssignOpen(false)} type="button" disabled={assignSaving}>
              取消
            </button>
            <span className="small muted">部门与岗位不选则保持原值；职级直接手输，保存后立即生效。</span>
          </div>
        </div>
      ) : null}

      {editOpen ? (
        <div className="talent-edit" role="group" aria-label="修正画像">
          <div className="talent-edit__head">
            <div>
              <div className="talent-edit__title">修正画像</div>
              <div className="talent-edit__desc">
                AI 解析错了就手动改：姓名、学历、技能、标签都能改。文本留空即清空，数字与日期留空表示不修改。
              </div>
            </div>
          </div>
          <div className="talent-edit__grid">
            <label className="field">
              <span className="field__label">姓名（必填）</span>
              <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="真实姓名" />
            </label>
            <label className="field">
              <span className="field__label">性别</span>
              <select className="input" value={form.gender} onChange={(e) => setForm({ ...form, gender: e.target.value })}>
                <option value="">未填</option>
                <option value="male">男</option>
                <option value="female">女</option>
                <option value="other">其他</option>
              </select>
            </label>
            <label className="field">
              <span className="field__label">年龄</span>
              <input className="input" type="number" min={16} max={70} value={form.age} onChange={(e) => setForm({ ...form, age: e.target.value })} placeholder="如 30" />
            </label>
            <label className="field">
              <span className="field__label">手机号</span>
              <input className="input" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} placeholder="11 位手机号" />
            </label>
            <label className="field">
              <span className="field__label">邮箱</span>
              <input className="input" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="name@example.com" />
            </label>
            <label className="field">
              <span className="field__label">最高学历</span>
              <select className="input" value={form.education} onChange={(e) => setForm({ ...form, education: e.target.value })}>
                {EDU_OPTIONS.map((o) => (
                  <option key={o.code} value={o.code}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span className="field__label">毕业院校</span>
              <input className="input" value={form.school} onChange={(e) => setForm({ ...form, school: e.target.value })} placeholder="留空即清空" />
            </label>
            <label className="field">
              <span className="field__label">所学专业</span>
              <input className="input" value={form.major} onChange={(e) => setForm({ ...form, major: e.target.value })} placeholder="留空即清空" />
            </label>
            <label className="field">
              <span className="field__label">总工作年限（年）</span>
              <input className="input" type="number" min={0} max={60} step={0.5} value={form.work_years} onChange={(e) => setForm({ ...form, work_years: e.target.value })} placeholder="留空不修改" />
            </label>
            <label className="field">
              <span className="field__label">司龄（年）</span>
              <input className="input" type="number" min={0} max={60} step={0.5} value={form.company_years} onChange={(e) => setForm({ ...form, company_years: e.target.value })} placeholder="留空不修改" />
            </label>
            <label className="field">
              <span className="field__label">入职日期</span>
              <input className="input" type="date" value={form.hire_date} onChange={(e) => setForm({ ...form, hire_date: e.target.value })} />
            </label>
            <label className="field talent-edit__wide">
              <span className="field__label">技能（逗号分隔，留空清空）</span>
              <input className="input" value={form.skills} onChange={(e) => setForm({ ...form, skills: e.target.value })} placeholder="如：BIM、施工管理、图纸会审" />
            </label>
            <label className="field talent-edit__wide">
              <span className="field__label">标签（逗号分隔，留空清空）</span>
              <input className="input" value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} placeholder="如：资深专家、本科学历" />
            </label>
            <label className="field talent-edit__wide">
              <span className="field__label">画像摘要</span>
              <textarea className="input talent-edit__summary" rows={3} value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} placeholder="一句话概括这个人，留空清空" />
            </label>
          </div>
          <div className="talent-edit__foot">
            <button className="btn btn--primary btn--sm" onClick={() => void saveEdit()} disabled={editSaving} type="button">
              {editSaving ? '保存中…' : '保存'}
            </button>
            <button className="btn btn--sm" onClick={() => setEditOpen(false)} type="button" disabled={editSaving}>
              取消
            </button>
            {editMsg ? <span className="small talent-edit__msg">{editMsg}</span> : null}
            <span className="small muted">保存后能力维度、语义召回用的画像会按修正后的信息自动重算。</span>
          </div>
        </div>
      ) : null}

      {error ? (
        <div className="talent-detail__inline-error" role="alert">
          {error}
        </div>
      ) : null}

      {/* Tabs */}
      <div className="tabs talent-detail__tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={tab === t.key}
            className={`tabs__item${tab === t.key ? ' tabs__item--active' : ''}`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ---------- 画像 ---------- */}
      {tab === 'profile' ? (
        profile ? (
          <div className="stack talent-detail__panel-body">
            <div className="talent-detail__profile-grid">
              <section className="panel">
                <header className="panel__head">
                  <div>
                    <div className="panel__title">能力维度</div>
                    <div className="panel__desc">实线为本人才，虚线为同岗位基准</div>
                  </div>
                  <div className="panel__action">
                    <span className="small muted num">
                      综合 <span className="strong">{score10(profile.overall_score)}</span>
                    </span>
                  </div>
                </header>
                <div className="panel__body">
                  <Chart
                    spec={{ type: 'radar', x: 'name', y: 'value' }}
                    data={radarData}
                    height={300}
                    emptyText="能力维度尚未生成，可先更新画像"
                  />
                  <div className="talent-detail__radar-legend">
                    <span className="talent-detail__legend-item">
                      <span className="talent-detail__legend-line talent-detail__legend-line--solid" aria-hidden="true" />
                      本人才
                    </span>
                    <span className="talent-detail__legend-item">
                      <span className="talent-detail__legend-line talent-detail__legend-line--dash" aria-hidden="true" />
                      同岗位基准
                    </span>
                  </div>
                </div>
              </section>

              <section className="panel">
                <header className="panel__head">
                  <div>
                    <div className="panel__title">AI 标签</div>
                    <div className="panel__desc">按类别归并，权重高者在前</div>
                  </div>
                </header>
                <div className="panel__body">
                  {groupedTags.length === 0 ? (
                    <Empty>这个人还没有生成标签，更新画像后会补齐。</Empty>
                  ) : (
                    <div className="tag-groups">
                      {groupedTags.map(([cat, list]) => (
                        <div className="tag-group" key={cat}>
                          <div className="tag-group__label">{tagCategoryLabel(cat)}</div>
                          <div className="tag-group__items">
                            {[...list]
                              .sort((a, b) => (b.weight ?? 0) - (a.weight ?? 0))
                              .map((t) => (
                                <span className="tag-chip" key={`${cat}-${t.name}`} title={t.weight ? `权重 ${t.weight}` : undefined}>
                                  {t.name}
                                </span>
                              ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </section>
            </div>

            <div className="talent-detail__insight-grid">
              <section className="panel">
                <header className="panel__head">
                  <div className="panel__title">优势亮点</div>
                </header>
                <div className="panel__body">
                  {profile.highlights.length === 0 ? (
                    <Empty>暂无明显优势标签，建议补充测评与项目履历。</Empty>
                  ) : (
                    <ul className="insight-list">
                      {profile.highlights.map((h, i) => (
                        <li key={i} className="insight-list__item">
                          <span className="insight-list__mark insight-list__mark--positive" aria-hidden="true" />
                          <span>{h}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </section>

              <section className="panel">
                <header className="panel__head">
                  <div className="panel__title">潜在风险</div>
                </header>
                <div className="panel__body">
                  {profile.risks.length === 0 ? (
                    <Empty>未识别到明确风险项。</Empty>
                  ) : (
                    <ul className="insight-list">
                      {profile.risks.map((r, i) => (
                        <li key={i} className="insight-list__item">
                          <span className="insight-list__mark insight-list__mark--warning" aria-hidden="true" />
                          <span>{r}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </section>

              <section className="panel">
                <header className="panel__head">
                  <div>
                    <div className="panel__title">适配岗位</div>
                    <div className="panel__desc">按匹配度排序</div>
                  </div>
                </header>
                <div className="panel__body">
                  {profile.fit_positions.length === 0 ? (
                    <Empty>暂无岗位适配结果，先跑一次岗位匹配。</Empty>
                  ) : (
                    <ul className="fit-list">
                      {[...profile.fit_positions]
                        .sort((a, b) => b.score - a.score)
                        .map((f) => (
                          <li className="fit-row" key={f.name}>
                            <div className="fit-row__head">
                              <span className="fit-row__name">{f.name}</span>
                              <span className="fit-row__score num">{Number(f.score).toFixed(1)}</span>
                            </div>
                            <div className="track">
                              <div className="track__fill" style={{ width: `${Math.min(100, Math.max(0, f.score))}%` }} />
                            </div>
                          </li>
                        ))}
                    </ul>
                  )}
                </div>
              </section>
            </div>

            <section className="panel panel--raised talent-detail__summary">
              <div className="talent-detail__summary-head">
                <IconSpark />
                <span>AI 研判小结</span>
                <span className="small muted" style={{ marginLeft: 'auto' }}>
                  生成于 {fmtDate(profile.generated_at)}
                </span>
              </div>
              <p className="talent-detail__summary-text">{profile.summary || '尚未生成研判小结。'}</p>
            </section>
          </div>
        ) : (
          <div className="talent-detail__panel-body">
            <Empty>
              这份档案还没有数字画像，点右上角「更新画像」由 AI 生成能力维度与标签。
            </Empty>
          </div>
        )
      ) : null}

      {/* ---------- 测评记录 ---------- */}
      {tab === 'assessments' ? (
        <div className="talent-detail__panel-body">
          {tasksLoading ? (
            <Loading rows={4} />
          ) : tasksError ? (
            <div className="talent-detail__inline-error row">
              <span>{tasksError}</span>
              <button className="link-btn" onClick={() => void loadTasks()} type="button">
                重试
              </button>
            </div>
          ) : tasks.length === 0 ? (
            <Empty>还没有下发过测评任务，可从右上角「发起测评」开始。</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>测评任务</th>
                  <th>下发时间</th>
                  <th>截止时间</th>
                  <th>状态</th>
                  <th className="num">得分</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {tasks.map((t) => (
                  <tr key={t.id}>
                    <td className="table__primary">{t.assessment_name}</td>
                    <td className="table__sub num">{fmtDate(t.created_at)}</td>
                    <td className="table__sub num">{fmtDate(t.deadline)}</td>
                    <td>
                      <Pill tone={statusTone(t.status)}>{TASK_STATUS_LABEL[t.status] ?? t.status}</Pill>
                    </td>
                    <td className="num">{t.score !== undefined && t.score !== null ? Number(t.score).toFixed(1) : '–'}</td>
                    <td className="num">
                      <Link className="link-btn" to={`/assessments/${t.id}`}>
                        查看
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ) : null}

      {/* ---------- 培训轨迹 ---------- */}
      {tab === 'training' ? (
        <div className="talent-detail__panel-body">
          {growthLoading ? (
            <Loading rows={4} />
          ) : growthError ? (
            <div className="talent-detail__inline-error row">
              <span>{growthError}</span>
              <button className="link-btn" onClick={() => void loadGrowth()} type="button">
                重试
              </button>
            </div>
          ) : growth.length === 0 ? (
            <Empty>还没有成长轨迹数据，完成一次测评或培训计划后开始记录。</Empty>
          ) : (
            <section className="panel">
              <header className="panel__head">
                <div>
                  <div className="panel__title">能力提升轨迹</div>
                  <div className="panel__desc">测评得分、培训完成度与绩效指数按月对比</div>
                </div>
              </header>
              <div className="panel__body">
                <Chart
                  spec={{ type: 'line', x: 'period', y: 'assessment' }}
                  data={growth as unknown as Record<string, unknown>[]}
                  option={growthOption}
                  height={300}
                  emptyText="暂无成长数据"
                />
                <div className="talent-detail__growth-legend">
                  {['测评得分', '培训完成度', '绩效指数'].map((name) => (
                    <span className="talent-detail__legend-item" key={name}>
                      <span className="talent-detail__legend-line talent-detail__legend-line--solid" aria-hidden="true" />
                      {name}
                    </span>
                  ))}
                </div>
                <p className="small muted talent-detail__growth-note">
                  共 <span className="num">{growth.length}</span> 个统计周期，最近一次为{' '}
                  <span className="num">{growth.length > 0 ? growth[growth.length - 1].period : '–'}</span>。
                </p>
              </div>
            </section>
          )}
        </div>
      ) : null}

      {/* ---------- RAG 问答 ---------- */}
      {tab === 'qa' ? (
        <div className="talent-detail__panel-body talent-qa">
          <div className="talent-qa__ask">
            <input
              className="input talent-qa__input"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void ask()
              }}
              placeholder="就这份档案提问，例如：他近两年的能力短板是什么？适合接哪个岗位？"
              aria-label="向这份档案提问"
            />
            <button className="btn btn--primary" onClick={() => void ask()} disabled={qaLoading || !question.trim()} type="button">
              {qaLoading ? '检索中…' : '提问'}
            </button>
          </div>

          {qaLoading ? (
            <Loading rows={3} />
          ) : qaError ? (
            <div className="talent-detail__inline-error">{qaError}</div>
          ) : !qaAsked ? (
            <Empty>输入问题后，系统会检索档案、测评与培训资料并给出带引用的回答。</Empty>
          ) : (
            <>
              <section className="panel talent-qa__answer">
                <div className="panel__body">
                  <div className="talent-qa__answer-label">回答</div>
                  <p className="talent-qa__answer-text">{answer || '没有检索到可支撑该问题的内容。'}</p>
                </div>
              </section>

              {citations.length > 0 ? (
                <div className="talent-qa__citations">
                  <div className="talent-qa__citations-label">引用来源（{citations.length}）</div>
                  <ul className="citation-list">
                    {citations.map((c) => (
                      <li className="citation-card" key={`${c.doc_id}-${c.index}`}>
                        <div className="citation-card__head">
                          <span className="citation-card__index num">[{c.index}]</span>
                          <span className="citation-card__title">{c.doc_title}</span>
                          <span className="citation-card__score num">相关度 {Number(c.score).toFixed(2)}</span>
                        </div>
                        <p className="citation-card__text">{c.chunk_text}</p>
                        {c.page ? <div className="citation-card__page small muted num">第 {c.page} 页</div> : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </>
          )}
        </div>
      ) : null}

      <div className="talent-detail__back">
        <Link to="/talents" className="link-btn">
          返回人才档案
          <IconArrowRight />
        </Link>
      </div>
    </>
  )
}
