import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import { assessmentApi, talentApi } from '../api/service'
import { SearchSelect } from '../components/SearchSelect'
import type { Assessment, AssessmentTask, PageResult, Talent } from '../types'

/* ---------------- 文案映射 ---------------- */
const STATUS_ZH: Record<string, string> = {
  active: '启用中',
  enabled: '启用中',
  draft: '草稿',
  archived: '已归档',
  disabled: '已停用',
  pending: '待作答',
  running: '作答中',
  submitted: '已提交',
  graded: '已评阅',
  completed: '已完成',
  expired: '已截止',
}

const CATEGORY_ZH: Record<string, string> = {
  comprehensive: '综合素质',
  professional: '专业能力',
  leadership: '管理领导力',
  personality: '性格倾向',
  skill: '岗位技能',
  general: '通用能力',
}

const zh = (s: string | undefined): string => (s ? STATUS_ZH[s] ?? s : '–')
const zhCategory = (s: string | undefined): string => (s ? CATEGORY_ZH[s] ?? s : '–')

function toItems<T>(raw: PageResult<T> | T[]): T[] {
  return Array.isArray(raw) ? raw : (raw as PageResult<T>).items
}

function fmtDate(iso: string | undefined): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const isSubmitted = (status: string) =>
  ['submitted', 'graded', 'completed', 'finished', 'evaluated'].includes(status.toLowerCase())

/* ---------------- 轻浮层 ---------------- */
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

export default function Assessments() {
  const [tab, setTab] = useState<'library' | 'tasks'>('library')
  const [assessments, setAssessments] = useState<Assessment[]>([])
  const [tasks, setTasks] = useState<AssessmentTask[]>([])
  const [talents, setTalents] = useState<Talent[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  // 千人千卷
  const [genFor, setGenFor] = useState<Assessment | null>(null)
  const [genForm, setGenForm] = useState({
    talent_id: '',
    position_level: '',
    focus: '',
    question_count: 10,
    difficulty: 'balanced',
    bank_only: true,
    source: 'all',
    paper_source: '',
  })
  const [genBusy, setGenBusy] = useState(false)
  const [genError, setGenError] = useState('')
  // 已导入的整卷（选了就把这套卷子原样下发）
  const [papers, setPapers] = useState<{ name: string; question_count: number; total_score: number }[]>([])

  // 下发测评
  const [dispatchOpen, setDispatchOpen] = useState(false)
  const [dispatchForm, setDispatchForm] = useState<{ assessment_id: string; talent_ids: number[]; deadline: string }>(
    { assessment_id: '', talent_ids: [], deadline: '' },
  )
  const [dispatchBusy, setDispatchBusy] = useState(false)
  const [dispatchError, setDispatchError] = useState('')

  // 导入题库（上传试卷 → 抽题入库）
  const [importOpen, setImportOpen] = useState(false)
  const [importFile, setImportFile] = useState<File | null>(null)
  const [importBusy, setImportBusy] = useState(false)
  const [importError, setImportError] = useState('')
  const [importResult, setImportResult] = useState<{
    engine: string
    status: 'created' | 'partial' | 'duplicate'
    extracted: number
    imported: number
    skipped: number
    no_answer: number
    hints: string[]
    questions: { question_type: string; dimension: string; stem: string; score: number }[]
  } | null>(null)

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const [a, t, tl] = await Promise.all([
        assessmentApi.list({ page_size: 50 }),
        assessmentApi.tasks({ page_size: 50 }),
        talentApi.list({ page_size: 200 }),
      ])
      setAssessments(toItems(a))
      setTasks(toItems(t))
      setTalents(toItems(tl))
      setState('ready')
    } catch (e) {
      setError(e instanceof Error ? e.message : '测评数据加载失败')
      setState('error')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const pendingCount = useMemo(() => tasks.filter((t) => !isSubmitted(t.status)).length, [tasks])

  const defaultDeadline = () => new Date(Date.now() + 7 * 864e5).toISOString().slice(0, 10)

  const openDispatch = (assessmentId?: number) => {
    setDispatchForm({
      assessment_id: assessmentId ? String(assessmentId) : assessments[0] ? String(assessments[0].id) : '',
      talent_ids: [],
      deadline: defaultDeadline(),
    })
    setDispatchError('')
    setDispatchOpen(true)
  }

  const openGenerate = async (a: Assessment) => {
    setGenFor(a)
    setGenForm({
      talent_id: '',
      position_level: '',
      focus: '',
      question_count: 10,
      difficulty: 'balanced',
      bank_only: true,
      source: 'all',
      paper_source: '',
    })
    setGenError('')
    setNotice('')
    try {
      setPapers(await assessmentApi.papers())
    } catch {
      setPapers([])
    }
  }

  const openImport = () => {
    setImportFile(null)
    setImportError('')
    setImportResult(null)
    setImportOpen(true)
  }

  const runImport = async () => {
    if (!importFile) {
      setImportError('请先选择试卷文件')
      return
    }
    setImportBusy(true)
    setImportError('')
    setImportResult(null)
    try {
      const form = new FormData()
      form.append('file', importFile)
      form.append('category', 'comprehensive')
      const res = await assessmentApi.importQuestions(form)
      setImportResult(res)
      // 三种结果分别提示：全新入库 / 部分重复 / 该试卷已存在
      const msg =
        res.status === 'duplicate'
          ? `该试卷已存在，请勿重复上传（「${res.filename}」识别 ${res.extracted} 题，全部与题库重复）`
          : res.status === 'partial'
            ? `「${res.filename}」成功入库 ${res.imported} 题，跳过 ${res.skipped} 题重复题目`
            : `「${res.filename}」成功入库 ${res.imported} 题`
      setNotice(msg)
      void load()
    } catch (e) {
      setImportError(e instanceof Error ? e.message : '上传失败')
    } finally {
      setImportBusy(false)
    }
  }

  const submitGenerate = async () => {
    if (!genFor) return
    if (!genForm.talent_id) {
      setGenError('请选择作答人才')
      return
    }
    setGenBusy(true)
    setGenError('')
    try {
      const ratioMap: Record<string, Record<string, number>> = {
        easy: { beginner: 0.6, intermediate: 0.3, advanced: 0.1 },
        balanced: { beginner: 0.3, intermediate: 0.5, advanced: 0.2 },
        hard: { beginner: 0.15, intermediate: 0.35, advanced: 0.5 },
      }
      const res = await assessmentApi.generate(genFor.id, {
        talent_id: Number(genForm.talent_id),
        position_level: genForm.position_level || undefined,
        focus: genForm.focus || undefined,
        question_count: genForm.question_count,
        difficulty_ratio: ratioMap[genForm.difficulty] ?? ratioMap.balanced,
        bank_only: genForm.bank_only,
        source: genForm.source,
        // 选整卷时不抽题：把这一整套卷子原样带走
        paper_source: genForm.paper_source || undefined,
      })
      const count = typeof res.question_count === 'number' ? res.question_count : undefined
      const name = typeof res.name === 'string' ? res.name : genFor.name
      const paperId = typeof res.paper_id === 'number' ? res.paper_id : undefined
      const total = typeof res.total_score === 'number' ? res.total_score : undefined
      setNotice(
        (genForm.paper_source
          ? `已按整卷生成「${name}」，共 ${count ?? 0} 道题、满分 ${total ?? 0} 分`
          : `已生成个性化试卷「${name}」${count ? `，共 ${count} 道题` : ''}`) +
          `${paperId ? `，试卷编号 #${paperId}（可下发测评）` : ''}。`,
      )
      setGenFor(null)
      await load()
    } catch (e) {
      setGenError(e instanceof Error ? e.message : '试卷生成失败')
    } finally {
      setGenBusy(false)
    }
  }

  const submitDispatch = async () => {
    if (!dispatchForm.assessment_id) {
      setDispatchError('请选择试卷')
      return
    }
    if (dispatchForm.talent_ids.length === 0) {
      setDispatchError('请至少选择一位人才')
      return
    }
    setDispatchBusy(true)
    setDispatchError('')
    try {
      await assessmentApi.createTasks({
        assessment_id: Number(dispatchForm.assessment_id),
        talent_ids: dispatchForm.talent_ids,
        deadline: dispatchForm.deadline,
      })
      setDispatchOpen(false)
      setNotice(`已下发 ${dispatchForm.talent_ids.length} 项测评任务，可在「测评任务」中查看。`)
      setTab('tasks')
      await load()
    } catch (e) {
      setDispatchError(e instanceof Error ? e.message : '下发失败')
    } finally {
      setDispatchBusy(false)
    }
  }

  const toggleTalent = (id: number) => {
    setDispatchForm((f) => ({
      ...f,
      talent_ids: f.talent_ids.includes(id) ? f.talent_ids.filter((x) => x !== id) : [...f.talent_ids, id],
    }))
  }

  return (
    <>
      <PageHeader
        title="AI 测评"
        sub={
          state === 'ready'
            ? `试卷库 ${assessments.length} 套 · 测评任务 ${tasks.length} 项 · 待作答 ${pendingCount} 项`
            : '按岗位能力模型生成试卷，作答后自动输出能力研判报告'
        }
        actions={
          <>
            <button className="btn" onClick={() => void load()}>
              刷新
            </button>
            <button className="btn" onClick={openImport}>
              导入题库
            </button>
            <button className="btn btn--primary" onClick={() => openDispatch()}>
              下发测评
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
        <div className="segmented" role="tablist" aria-label="测评视图">
          <button
            role="tab"
            aria-selected={tab === 'library'}
            className={`segmented__item${tab === 'library' ? ' segmented__item--active' : ''}`}
            onClick={() => setTab('library')}
          >
            测评活动
          </button>
          <button
            role="tab"
            aria-selected={tab === 'tasks'}
            className={`segmented__item${tab === 'tasks' ? ' segmented__item--active' : ''}`}
            onClick={() => setTab('tasks')}
          >
            测评任务
          </button>
        </div>
        <div className="muted small" style={{ marginLeft: 'auto' }}>
          千人千卷：按人才职级与能力短板重排题目，同一套试卷不同人不同题
        </div>
      </div>

      {state === 'loading' ? (
        <Panel title={tab === 'library' ? '试卷库' : '测评任务'}>
          <Loading rows={5} />
        </Panel>
      ) : null}

      {state === 'error' ? (
        <Panel title="测评数据">
          <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 12, alignItems: 'center' }}>
            <span>{error || '加载失败，请稍后重试'}</span>
            <button className="btn btn--sm" onClick={() => void load()}>
              重试
            </button>
          </div>
        </Panel>
      ) : null}

      {state === 'ready' && tab === 'library' ? (
        <Panel title="试卷库" desc="测评活动与可用试卷，可按人才即时生成个性化版本" flush>
          <div style={{ padding: '8px 16px 16px' }}>
            {assessments.length === 0 ? (
              <Empty>还没有可用试卷，先在题库中创建测评活动。</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>名称</th>
                    <th>类别</th>
                    <th className="num">题量</th>
                    <th className="num">时长</th>
                    <th>状态</th>
                    <th style={{ textAlign: 'right' }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {assessments.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <div className="table__primary">{a.name}</div>
                        <div className="table__sub mono">{a.code}</div>
                      </td>
                      <td>{zhCategory(a.category)}</td>
                      <td className="num">{a.question_count}</td>
                      <td className="num">{a.duration_min} 分钟</td>
                      <td>
                        <Pill tone={statusTone(a.status)}>{zh(a.status)}</Pill>
                      </td>
                      <td>
                        <div className="row" style={{ justifyContent: 'flex-end' }}>
                          <button className="btn btn--sm" onClick={() => openGenerate(a)}>
                            生成试卷
                          </button>
                          <button className="btn btn--sm btn--ghost" onClick={() => openDispatch(a.id)}>
                            下发
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Panel>
      ) : null}

      {state === 'ready' && tab === 'tasks' ? (
        <Panel title="测评任务" desc="按截止时间排序，未提交的任务可直接进入作答" flush>
          <div style={{ padding: '8px 16px 16px' }}>
            {tasks.length === 0 ? (
              <Empty>暂无测评任务，使用「下发测评」指派给人才。</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>人才</th>
                    <th>试卷</th>
                    <th>状态</th>
                    <th className="num">得分</th>
                    <th>截止时间</th>
                    <th style={{ textAlign: 'right' }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {tasks.map((t) => (
                    <tr key={t.id}>
                      <td>
                        <div className="table__primary">{t.talent_name}</div>
                        <div className="table__sub">{t.dept_name}</div>
                      </td>
                      <td>{t.assessment_name}</td>
                      <td>
                        <Pill tone={statusTone(t.status)}>{zh(t.status)}</Pill>
                      </td>
                      <td className="num">
                        {typeof t.score === 'number' ? (
                          t.score
                        ) : (
                          <span className="muted">–</span>
                        )}
                      </td>
                      <td className="small">{fmtDate(t.deadline)}</td>
                      <td style={{ textAlign: 'right' }}>
                        <Link className="btn btn--sm" to={`/assessments/${t.id}`}>
                          {isSubmitted(t.status) ? '查看报告' : '去作答'}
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

      {genFor ? (
        <Overlay
          title={`生成个性化试卷 · ${genFor.name}`}
          desc="按人才能力画像重排题目与难度，题量保持原试卷规模"
          onClose={() => (genBusy ? undefined : setGenFor(null))}
          footer={
            <>
              <button className="btn" onClick={() => setGenFor(null)} disabled={genBusy}>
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
              <span className="field__label">作答人才</span>
              <SearchSelect
                value={genForm.talent_id}
                options={talents.map((t) => ({
                  value: String(t.id),
                  label: t.name,
                  hint: [t.dept_name, t.position_name, t.level].filter(Boolean).join(' · '),
                }))}
                onChange={(v) =>
                  setGenForm((f) => {
                    const t = talents.find((x) => String(x.id) === v)
                    return { ...f, talent_id: v, position_level: t?.level ?? f.position_level }
                  })
                }
                placeholder="输入姓名 / 部门 / 职级搜索"
                emptyText="没有匹配的人才"
                helper={`默认题库 ${genFor.question_count} 道，生成后按人才短板替换 30% 题目`}
              />
            </label>
            <label className="field">
              <span className="field__label">目标职级</span>
              <input
                className="input"
                value={genForm.position_level}
                onChange={(e) => setGenForm((f) => ({ ...f, position_level: e.target.value }))}
                placeholder="如 P6 / 高级工程师"
              />
            </label>
            <label className="field">
              <span className="field__label">侧重方向（可选）</span>
              <input
                className="input"
                value={genForm.focus}
                onChange={(e) => setGenForm((f) => ({ ...f, focus: e.target.value }))}
                placeholder="如 数据分析、团队管理、云原生架构"
              />
            </label>
            <label className="field">
              <span className="field__label">组卷方式</span>
              <select
                className="input"
                value={genForm.paper_source}
                onChange={(e) => setGenForm((f) => ({ ...f, paper_source: e.target.value }))}
              >
                <option value="">按条件抽题（千人千卷）</option>
                {papers.map((p) => (
                  <option key={p.name} value={p.name}>
                    整卷 · {p.name}（{p.question_count} 题 / {p.total_score} 分）
                  </option>
                ))}
              </select>
              <span className="field__hint">
                {genForm.paper_source
                  ? '整卷模式：这套卷子的题全部下发，按卷面顺序排，满分就是卷面满分'
                  : '抽题模式：按人才、题量、难度配比从题库里挑题'}
              </span>
            </label>
            {!genForm.paper_source ? (
              <>
                <label className="field">
                  <span className="field__label">题目数量</span>
                  <input
                    className="input"
                    type="number"
                    min={3}
                    max={50}
                    value={genForm.question_count}
                    onChange={(e) =>
                      setGenForm((f) => ({
                        ...f,
                        question_count: Math.max(3, Math.min(50, Number(e.target.value) || 10)),
                      }))
                    }
                  />
                </label>
                <label className="field">
                  <span className="field__label">难度配比</span>
                  <select
                    className="input"
                    value={genForm.difficulty}
                    onChange={(e) => setGenForm((f) => ({ ...f, difficulty: e.target.value }))}
                  >
                    <option value="easy">偏易（60% 基础）</option>
                    <option value="balanced">均衡（推荐）</option>
                    <option value="hard">偏难（50% 高阶）</option>
                  </select>
                </label>
                <label className="row" style={{ alignItems: 'center', gap: 8, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={genForm.bank_only}
                    onChange={(e) => setGenForm((f) => ({ ...f, bank_only: e.target.checked }))}
                  />
                  <span className="small">只从自建题库抽题（含「导入题库」上传的题目）</span>
                </label>
                <label className="field">
                  <span className="field__label">题目来源</span>
                  <select
                    className="input"
                    value={genForm.source}
                    onChange={(e) => setGenForm((f) => ({ ...f, source: e.target.value }))}
                  >
                    <option value="all">全部题库（含系统预置）</option>
                    <option value="uploaded">仅「导入题库」上传的题</option>
                  </select>
                  <span className="field__hint">
                    选「仅上传」时，系统预置的演示题不参与组卷；上传题不够会自动回退
                  </span>
                </label>
              </>
            ) : (
              <div className="small muted">
                整卷模式下「题目数量 / 难度配比 / 题目来源」不生效——卷子里有多少题就下发多少题。
              </div>
            )}
            {genError ? (
              <div style={{ color: 'var(--negative)', fontSize: 13 }} role="alert">
                {genError}
              </div>
            ) : null}
          </div>
        </Overlay>
      ) : null}

      {dispatchOpen ? (
        <Overlay
          title="下发测评"
          desc="选择试卷、人才与截止时间，任务将出现在人才待办中"
          onClose={() => (dispatchBusy ? undefined : setDispatchOpen(false))}
          footer={
            <>
              <button className="btn" onClick={() => setDispatchOpen(false)} disabled={dispatchBusy}>
                取消
              </button>
              <button className="btn btn--primary" onClick={() => void submitDispatch()} disabled={dispatchBusy}>
                {dispatchBusy ? '下发中…' : `确认下发（${dispatchForm.talent_ids.length}）`}
              </button>
            </>
          }
        >
          <div className="stack" style={{ gap: 16 }}>
            <label className="field">
              <span className="field__label">试卷</span>
              <select
                className="select"
                value={dispatchForm.assessment_id}
                onChange={(e) => setDispatchForm((f) => ({ ...f, assessment_id: e.target.value }))}
              >
                <option value="">请选择试卷</option>
                {assessments.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} · {a.question_count} 题 / {a.duration_min} 分钟
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span className="field__label">截止时间</span>
              <input
                type="date"
                className="input"
                value={dispatchForm.deadline}
                onChange={(e) => setDispatchForm((f) => ({ ...f, deadline: e.target.value }))}
              />
            </label>
            <div className="field">
              <span className="field__label">测评人才（已选 {dispatchForm.talent_ids.length} 人）</span>
              <div
                style={{
                  maxHeight: 220,
                  overflowY: 'auto',
                  border: '1px solid var(--border)',
                  borderRadius: 'var(--radius-control)',
                  padding: '4px 10px',
                }}
              >
                {talents.length === 0 ? (
                  <div className="muted small" style={{ padding: '8px 0' }}>
                    暂无可选人才档案
                  </div>
                ) : (
                  talents.map((t) => (
                    <label
                      key={t.id}
                      className="row"
                      style={{ height: 36, cursor: 'pointer', fontSize: 13, borderBottom: '1px solid var(--rule)' }}
                    >
                      <input
                        type="checkbox"
                        checked={dispatchForm.talent_ids.includes(t.id)}
                        onChange={() => toggleTalent(t.id)}
                      />
                      <span>{t.name}</span>
                      <span className="muted small">
                        {t.dept_name} · {t.level}
                      </span>
                    </label>
                  ))
                )}
              </div>
            </div>
            {dispatchError ? (
              <div style={{ color: 'var(--negative)', fontSize: 13 }} role="alert">
                {dispatchError}
              </div>
            ) : null}
          </div>
        </Overlay>
      ) : null}

      {importOpen ? (
        <Overlay
          title="导入题库"
          desc="上传试卷文件，自动识别题目并入题库（支持 docx / pdf / md / txt）"
          onClose={() => setImportOpen(false)}
          footer={
            <>
              <button className="btn btn--ghost" onClick={() => setImportOpen(false)} disabled={importBusy}>
                取消
              </button>
              <button className="btn btn--primary" onClick={() => void runImport()} disabled={importBusy || !importFile}>
                {importBusy ? '识别中…' : '开始识别'}
              </button>
            </>
          }
        >
          <div style={{ display: 'grid', gap: 14 }}>
            <div>
              <label className="small muted" htmlFor="exam-file">
                试卷文件
              </label>
              <input
                id="exam-file"
                type="file"
                accept=".docx,.pdf,.md,.txt,.markdown"
                onChange={(e) => {
                  setImportFile(e.target.files?.[0] ?? null)
                  setImportError('')
                  setImportResult(null)
                }}
                style={{ display: 'block', marginTop: 6, fontSize: 13 }}
              />
              <div className="small muted" style={{ marginTop: 6 }}>
                单文件上限 20MB。扫描件/图片需先做 OCR，否则提取不到文本。
              </div>
            </div>

            {importError ? (
              <div style={{ color: 'var(--negative)', fontSize: 13 }} role="alert">
                {importError}
              </div>
            ) : null}

            {importResult ? (
              <div className="panel" style={{ padding: 12, background: 'var(--surface-2)' }}>
                <div style={{ marginBottom: 8 }}>
                  <Pill tone={importResult.status === 'duplicate' ? 'warning' : 'positive'}>
                    {importResult.status === 'created'
                      ? '成功入库'
                      : importResult.status === 'partial'
                        ? '部分重复'
                        : '该试卷已存在'}
                  </Pill>
                  <span style={{ fontSize: 13, marginLeft: 8 }}>
                    {importResult.status === 'duplicate'
                      ? `识别 ${importResult.extracted} 题，全部与题库重复，未新增`
                      : `识别 ${importResult.extracted} 题 · 入库 ${importResult.imported} 题` +
                        (importResult.skipped ? ` · 跳过重复 ${importResult.skipped} 题` : '')}
                  </span>
                  <span className="muted small" style={{ marginLeft: 8 }}>
                    （{importResult.engine === 'rule' ? '规则识别' : '模型识别'}）
                  </span>
                </div>
                {(importResult.hints ?? []).map((h, i) => (
                  <div key={i} className="small" style={{ color: 'var(--warning, #a15c00)', marginBottom: 6 }}>
                    ⚠ {h}
                  </div>
                ))}
                {importResult.questions.length ? (
                  <div style={{ maxHeight: 220, overflowY: 'auto', display: 'grid', gap: 6 }}>
                    {importResult.questions.map((q, i) => (
                      <div key={i} className="small" style={{ display: 'flex', gap: 8 }}>
                        <span className="muted" style={{ minWidth: 28 }}>
                          {i + 1}.
                        </span>
                        <span style={{ flex: 1 }}>{q.stem}</span>
                        <span className="muted" style={{ whiteSpace: 'nowrap' }}>
                          {q.dimension} · {q.score}分
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="small muted">
                    这份试卷的题目全部已在题库中，没有新增。如需重新导入，请先在题库里删除旧题目。
                  </div>
                )}
              </div>
            ) : null}
          </div>
        </Overlay>
      ) : null}
    </>
  )
}
