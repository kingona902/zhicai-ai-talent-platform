import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent, DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Empty, Loading, PageHeader, Pill } from '../components/ui'
import { IconCheck, IconClose, IconDoc, IconRefresh, IconSpark, IconUpload } from '../components/icons'
import { talentApi, orgApi } from '../api/service'
import { ApiError } from '../api/client'
import type { Department, Position } from '../types'
import { SearchSelect } from '../components/SearchSelect'
import './TalentImport.css'

/** 常见职级（与岗位 level_min/level_max 同一套写法，可手输） */
const LEVEL_SUGGESTIONS = ['P4', 'P5', 'P6', 'P7', 'P8', 'M1', 'M2', 'M3', 'T3', 'T4', 'T5']

/** 契约未给 /talents/parse 的精确 schema，这里按可能的字段做防御式解析 */
interface ParsedFields {
  name: string
  age: string
  education: string
  school: string
  major: string
  work_years: string
  phone: string
  email: string
  skills: string[]
}

interface ParsedTag {
  name: string
  category: string
}

interface DuplicateInfo {
  name: string
  employee_no?: string
  similarity: number
}

interface ParsedResult {
  fields: ParsedFields
  tags: ParsedTag[]
  duplicates: DuplicateInfo[]
  steps: { node: string; name: string; status: string; duration_ms?: number; summary?: string }[]
  warnings: string[]
  mode: string
  summary: string
  raw: Record<string, unknown>
  taskId?: number | string
}

/** 批量导入逐份结果（与后端 /talents/import 的 results 元素对齐） */
interface BatchItemResult {
  filename: string
  status: 'success' | 'failed' | 'duplicate'
  talent_id?: number
  name?: string
  error?: string
  reason?: string
  duplicate?: { talent_id?: number; name: string; employee_no?: string }
}

/** 批量导入每批发送的文件数：解析要逐份调 LLM/MinerU，须与后端 RESUME_IMPORT_BATCH_MAX 对齐 */
const BATCH_CHUNK = (() => {
  const n = Number(import.meta.env.VITE_RESUME_IMPORT_BATCH_MAX)
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 20
})()

const LOCAL_STEPS = ['清洗文本', '字段标准化', '技能抽取', '标签生成', '查重比对']
const STEP_INTERVAL = 380

/** 后端学历枚举 → 中文展示（与 backend/app/models/mixins.py Education 对齐） */
const EDU_LABEL: Record<string, string> = {
  doctor: '博士',
  master: '硕士',
  bachelor: '本科',
  college: '大专',
  high_school: '高中及以下',
  other: '其他',
  // 兼容历史脏值
  博士: '博士',
  硕士: '硕士',
  研究生: '硕士',
  本科: '本科',
  大专: '大专',
  专科: '大专',
}

function eduLabel(v: string): string {
  if (!v) return ''
  return EDU_LABEL[v] || v
}

/** 中文/任意写法 → 后端学历枚举码（与 models.mixins.Education 对齐） */
function toEduCode(v: string): string {
  const s = (v || '').trim()
  if (!s) return 'bachelor'
  if (['doctor', 'master', 'bachelor', 'college', 'high_school', 'other'].includes(s)) return s
  if (['博士', '博士研究生'].includes(s)) return 'doctor'
  if (['硕士', '研究生', '硕士研究生', 'MBA'].includes(s)) return 'master'
  if (['本科', '学士', '大学'].includes(s)) return 'bachelor'
  if (['大专', '专科', '高职'].includes(s)) return 'college'
  if (['高中', '中专', '中职', '技校'].includes(s)) return 'high_school'
  // 包含关系兜底
  if (s.includes('博士')) return 'doctor'
  if (s.includes('硕士') || s.includes('研究生')) return 'master'
  if (s.includes('本科') || s.includes('学士')) return 'bachelor'
  if (s.includes('大专') || s.includes('专科')) return 'college'
  if (s.includes('高中') || s.includes('中专')) return 'high_school'
  return 'bachelor'
}

function asRecord(v: unknown): Record<string, unknown> {
  return v && typeof v === 'object' ? (v as Record<string, unknown>) : {}
}

function asArray(v: unknown): unknown[] {
  return Array.isArray(v) ? v : []
}

function str(v: unknown, fallback = ''): string {
  if (v === null || v === undefined) return fallback
  if (typeof v === 'string') return v
  if (typeof v === 'number') return String(v)
  return fallback
}

function numish(v: unknown): number {
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

/** 九维画像对象的特征键（用于把它和「字段对象」区分开） */
const PROFILE_KEYS = [
  'professional_score',
  'skill_score',
  'management_score',
  'communication_score',
  'innovation_score',
  'execution_score',
  'learning_score',
  'digital_score',
  'ethics_score',
]

function looksLikeProfile(v: unknown): boolean {
  const o = asRecord(v)
  return PROFILE_KEYS.some((k) => typeof o[k] === 'number')
}

/** 拆掉 Agent 运行记录外壳，拿到真正承载字段的对象 */
function unwrapPayload(raw: Record<string, unknown>): Record<string, unknown> {
  // 形态 1：Agent 运行记录 { run_no, steps, output: {...}, state: {...} }
  const out = asRecord(raw.output)
  if (Object.keys(out).length > 0) return out
  // 形态 2：批量导入包装 { results: [{ parsed: {...} }] }
  const results = asArray(raw.results)
  if (results.length > 0) {
    const first = asRecord(results[0])
    const parsed = asRecord(first.parsed)
    if (Object.keys(parsed).length > 0) return parsed
  }
  // 形态 3：{ data: {...} }
  const data = asRecord(raw.data)
  if (Object.keys(data).length > 0) return data
  return raw
}

function pickFields(src: Record<string, unknown>): Record<string, unknown> {
  // 字段可能在根、employee、profile、fields 下；profile 若是九维评分则跳过
  if (asRecord(src.employee) && Object.keys(asRecord(src.employee)).length > 0) {
    return asRecord(src.employee)
  }
  const fields = asRecord(src.fields)
  if (Object.keys(fields).length > 0) return fields
  if (!looksLikeProfile(src.profile)) {
    const prof = asRecord(src.profile)
    if (Object.keys(prof).length > 0) return prof
  }
  return src
}

function normalizeResult(raw0: Record<string, unknown>): ParsedResult {
  const raw = unwrapPayload(raw0)
  const fieldsSrc = pickFields(raw)
  const skillsRaw = raw.skills ?? fieldsSrc.skills
  const skills = Array.isArray(skillsRaw)
    ? skillsRaw
        .map((s) => (typeof s === 'string' ? s : str(asRecord(s).name)))
        .map((s) => s.trim())
        .filter(Boolean)
    : str(skillsRaw)
        .split(/[、,，;；\s]+/)
        .filter(Boolean)

  const workYears = fieldsSrc.work_years ?? fieldsSrc.tenure_years ?? fieldsSrc.experience_years
  const fields: ParsedFields = {
    name: str(fieldsSrc.name),
    age: str(fieldsSrc.age),
    education: eduLabel(str(fieldsSrc.education)),
    school: str(fieldsSrc.school),
    major: str(fieldsSrc.major),
    work_years: workYears === undefined || workYears === null ? '' : str(workYears),
    phone: str(fieldsSrc.phone),
    email: str(fieldsSrc.email),
    skills,
  }

  const tagsRaw = asArray(raw.tags ?? fieldsSrc.tags)
  const tags: ParsedTag[] = tagsRaw
    .map((t) => {
      if (typeof t === 'string') return { name: t, category: 'ability' }
      const o = asRecord(t)
      return { name: str(o.name ?? o.label), category: str(o.category, 'ability') }
    })
    .filter((t) => t.name)

  const dupRaw = asArray(raw.duplicates ?? raw.duplicate ?? raw.similar)
  const duplicates: DuplicateInfo[] = dupRaw.map((d) => {
    const o = asRecord(d)
    const sim = o.similarity ?? o.score ?? o.similar
    return {
      name: str(o.name ?? o.talent_name, '未知档案'),
      employee_no: str(o.employee_no) || undefined,
      similarity: numish(sim),
    }
  })

  const stepsRaw = asArray(raw0.steps ?? raw.steps)
  const steps = stepsRaw.map((s) => {
    const o = asRecord(s)
    return {
      node: str(o.node ?? o.key ?? o.node_key),
      name: str(o.name ?? o.title ?? o.node ?? o.key),
      status: str(o.status, 'done'),
      duration_ms: typeof o.duration_ms === 'number' ? o.duration_ms : undefined,
      summary: str(o.summary) || undefined,
    }
  })

  return {
    fields,
    tags,
    duplicates,
    steps,
    warnings: asArray(raw.warnings).map((w) => str(w)).filter(Boolean),
    mode: str(raw.extract_mode ?? raw.mode),
    summary: str(raw.summary),
    raw,
    taskId: raw.task_id as number | string | undefined,
  }
}

export default function TalentImport() {
  const nav = useNavigate()
  const [text, setText] = useState('')
  const [fileName, setFileName] = useState('')
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement | null>(null)

  const [parsing, setParsing] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<ParsedResult | null>(null)

  /** 本地分步进度（后端未返回 steps 时使用） */
  const [stepIndex, setStepIndex] = useState(0)
  const timerRef = useRef<number | null>(null)

  const [saving, setSaving] = useState(false)
  const [savedMsg, setSavedMsg] = useState('')

  /* ---------- 批量导入模式 ----------
     定岗不在批量里做（逐份选部门岗位不现实），入库后在人才档案里逐份补，
     所以这里只收集文件、分批发送、展示逐份结果。 */
  const [mode, setMode] = useState<'single' | 'batch'>('single')
  const [batchFiles, setBatchFiles] = useState<File[]>([])
  const [batchRunning, setBatchRunning] = useState(false)
  const [batchProgress, setBatchProgress] = useState({ done: 0, total: 0 })
  const [batchResults, setBatchResults] = useState<BatchItemResult[]>([])
  const [batchDone, setBatchDone] = useState(false)

  /* 入库时一并定岗：部门 / 岗位 / 职级。
     解析结果只给了「人是什么样」，定岗是 HR 的判断，必须在入库这一刻做掉，
     否则入库后档案里部门岗位职级全是空的，后面还得再补一次。 */
  const [depts, setDepts] = useState<Department[]>([])
  const [positions, setPositions] = useState<Position[]>([])
  const [deptId, setDeptId] = useState('')
  const [positionId, setPositionId] = useState('')
  const [level, setLevel] = useState('')

  // 解析出结果后准备组织架构数据，并清掉上一份的选择
  useEffect(() => {
    if (!result) return
    setDeptId('')
    setPositionId('')
    setLevel('')
    let alive = true
    void (async () => {
      try {
        const [d, p] = await Promise.all([orgApi.departments(), orgApi.positions()])
        if (!alive) return
        setDepts(d)
        setPositions(p)
      } catch {
        // 组织架构取不到不阻断入库——可以留空，入库后再在人才档案里补
        if (alive) {
          setDepts([])
          setPositions([])
        }
      }
    })()
    return () => {
      alive = false
    }
  }, [result])

  const stopTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current)
      timerRef.current = null
    }
  }, [])

  /** 批量文件去重追加（同名同大小视为同一份） */
  const addBatchFiles = (list: File[]) => {
    setBatchFiles((prev) => {
      const seen = new Set(prev.map((f) => `${f.name}:${f.size}`))
      const fresh = list.filter((f) => !seen.has(`${f.name}:${f.size}`))
      return fresh.length > 0 ? [...prev, ...fresh] : prev
    })
    setBatchDone(false)
    setBatchResults([])
  }

  const removeBatchFile = (idx: number) => {
    setBatchFiles((prev) => prev.filter((_, i) => i !== idx))
  }

  const switchMode = (next: 'single' | 'batch') => {
    if (next === mode) return
    setMode(next)
    setError('')
    setSavedMsg('')
    if (next === 'batch') {
      setResult(null)
    } else {
      setBatchFiles([])
      setBatchResults([])
      setBatchDone(false)
      setBatchProgress({ done: 0, total: 0 })
    }
  }

  /** 批量导入：分批发送（每批 BATCH_CHUNK 份），逐份出结果。
      中途失败不丢已完成的结果——保留在右侧，剩下的文件可以继续导。 */
  const runBatch = async () => {
    if (batchFiles.length === 0) {
      setError('请先选择简历文件（可多选）。')
      return
    }
    setBatchRunning(true)
    setError('')
    setSavedMsg('')
    setBatchResults([])
    setBatchDone(false)
    setBatchProgress({ done: 0, total: batchFiles.length })
    const all: BatchItemResult[] = []
    try {
      for (let i = 0; i < batchFiles.length; i += BATCH_CHUNK) {
        const slice = batchFiles.slice(i, i + BATCH_CHUNK)
        const form = new FormData()
        slice.forEach((f) => form.append('files', f))
        const raw = await talentApi.upload(form)
        asArray(asRecord(raw).results).forEach((r) => {
          const o = asRecord(r)
          const dup = asRecord(o.duplicate)
          all.push({
            filename: str(o.filename, '未命名文件'),
            status: str(o.status, 'failed') as BatchItemResult['status'],
            talent_id: typeof o.talent_id === 'number' ? o.talent_id : undefined,
            name: str(o.name) || undefined,
            error: str(o.error) || undefined,
            reason: str(o.reason) || undefined,
            duplicate:
              Object.keys(dup).length > 0
                ? {
                    talent_id: typeof dup.talent_id === 'number' ? dup.talent_id : undefined,
                    name: str(dup.name),
                    employee_no: str(dup.employee_no) || undefined,
                  }
                : undefined,
          })
        })
        setBatchResults([...all])
        setBatchProgress({ done: Math.min(i + slice.length, batchFiles.length), total: batchFiles.length })
      }
      setBatchDone(true)
    } catch (e) {
      setError(
        e instanceof ApiError
          ? `批量导入中断：${e.message}。已导入的 ${all.length} 份结果保留在右侧，剩余文件可继续导入。`
          : '批量导入失败，请稍后重试。',
      )
    } finally {
      setBatchRunning(false)
    }
  }

  useEffect(() => stopTimer, [stopTimer])

  const startSteps = useCallback(() => {
    stopTimer()
    setStepIndex(0)
    timerRef.current = window.setInterval(() => {
      setStepIndex((i) => (i >= LOCAL_STEPS.length - 1 ? i : i + 1))
    }, STEP_INTERVAL)
  }, [stopTimer])

  const readFile = async (file: File) => {
    setFileName(file.name)
    setError('')
    setResult(null)
    const lower = file.name.toLowerCase()
    // 只有纯文本类文件能直接读出正文；docx / pdf / 图片交给后端解析
    if (lower.endsWith('.txt') || lower.endsWith('.md') || file.type.startsWith('text/')) {
      try {
        const content = await file.text()
        setText(content.slice(0, 20000))
      } catch {
        setText('')
      }
    } else {
      setText('')
    }
  }

  const onPick = (e: ChangeEvent<HTMLInputElement>) => {
    const list = Array.from(e.target.files ?? [])
    if (list.length === 0) return
    if (mode === 'batch') {
      addBatchFiles(list)
      return
    }
    void readFile(list[0])
  }

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setDragging(false)
    const list = Array.from(e.dataTransfer.files ?? [])
    if (list.length === 0) return
    if (mode === 'batch') {
      addBatchFiles(list)
      return
    }
    void readFile(list[0])
  }

  const runParse = async () => {
    const body = text.trim()
    if (!body && !fileName) {
      setError('请粘贴简历文本，或先选择一份简历文件。')
      return
    }
    setParsing(true)
    setError('')
    setResult(null)
    setSavedMsg('')
    startSteps()
    try {
      let raw: Record<string, unknown>
      if (body) {
        raw = await talentApi.parse({ text: body, filename: fileName || undefined })
      } else {
        // 无文本时走文件上传（多文件接口，取第一个文件）
        const input = inputRef.current
        const file = input?.files?.[0]
        if (!file) {
          setError('没有可上传的文件，请重新选择。')
          return
        }
        const form = new FormData()
        form.append('files', file)
        // persist=false：只抽文本+解析，不落库。落库等下面「确认入库」
        // 走创建接口——这里若也建档，一条简历会出现两条档案。
        raw = await talentApi.upload(form, { persist: 'false' })
        // 单份上传接口可能返回任务对象，尝试再解析一次文本
        const maybeText = str(raw.text ?? asRecord(raw.result).text)
        if (maybeText) raw = await talentApi.parse({ text: maybeText, filename: file.name })
      }
      const normalized = normalizeResult(raw)
      // 至少要有姓名或技能，否则视为解析失败（给出可操作的提示）
      const hasAny =
        Boolean(normalized.fields.name) ||
        normalized.fields.skills.length > 0 ||
        Boolean(normalized.fields.phone) ||
        Boolean(normalized.fields.education)
      if (!hasAny) {
        setError(
          '未能从这份简历中识别出任何字段。请确认粘贴的是简历正文（含姓名、联系方式等），或换用 txt/docx 文件重试。',
        )
      }
      setResult(normalized)
      if (normalized.steps.length > 0) setStepIndex(normalized.steps.length - 1)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '简历解析失败，请稍后重试。')
    } finally {
      stopTimer()
      setParsing(false)
    }
  }

  const confirmSave = async () => {
    if (!result) return
    if (!result.fields.name.trim()) {
      setError('缺少姓名，无法入库。请先补充姓名后再确认。')
      return
    }
    setSaving(true)
    setError('')
    try {
      /* 入库：把结构化字段 + 标签提交给创建档案接口
         注意字段名必须与 TalentCreate 契约一致：work_years（不是 tenure_years），
         education 必须是枚举码（doctor/master/bachelor/college/high_school）。 */
      const eduCode = toEduCode(result.fields.education)
      await talentApi.create({
        name: result.fields.name.trim(),
        age: result.fields.age ? Number(result.fields.age) : undefined,
        education: eduCode,
        school: result.fields.school || undefined,
        major: result.fields.major || undefined,
        work_years: result.fields.work_years ? Number(result.fields.work_years) : 0,
        skills: result.fields.skills,
        tags: result.tags.map((t) => t.name),
        // 定岗信息（可留空，后端只存传入的字段）
        dept_id: deptId ? Number(deptId) : undefined,
        position_id: positionId ? Number(positionId) : undefined,
        level: level.trim() || undefined,
      })
      setSavedMsg('已确认入库，可在人才档案里继续完善。')
      setResult(null)
      setText('')
      setFileName('')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '入库失败，请稍后重试。')
    } finally {
      setSaving(false)
    }
  }

  const steps = result?.steps && result.steps.length > 0 ? result.steps.map((s) => s.name || s.node) : LOCAL_STEPS
  const activeStep = result?.steps && result.steps.length > 0 ? steps.length - 1 : stepIndex

  const dupCount = result?.duplicates.length ?? 0

  return (
    <>
      <PageHeader
        title="简历智能解析"
        sub="上传或粘贴简历，AI 抽取结构字段、生成能力标签并做查重比对。"
        actions={
          <button className="btn btn--ghost btn--sm" onClick={() => nav('/talents')} type="button">
            返回人才档案
          </button>
        }
      />

      <div className="import__mode" role="tablist" aria-label="导入方式">
        <button
          className={`mode-btn${mode === 'single' ? ' mode-btn--active' : ''}`}
          type="button"
          role="tab"
          aria-selected={mode === 'single'}
          onClick={() => switchMode('single')}
        >
          单份解析
        </button>
        <button
          className={`mode-btn${mode === 'batch' ? ' mode-btn--active' : ''}`}
          type="button"
          role="tab"
          aria-selected={mode === 'batch'}
          onClick={() => switchMode('batch')}
        >
          批量导入
        </button>
      </div>

      <div className="import">
        {/* ---------- 左：投递区 ---------- */}
        <section className="import__left">
          <div
            className={`dropzone${dragging ? ' dropzone--active' : ''}`}
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            onClick={() => inputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') inputRef.current?.click()
            }}
          >
            <IconUpload width={22} height={22} />
            <div className="dropzone__title">
              {mode === 'batch' ? '把简历拖到这里（可多份），或点击选择文件' : '把简历拖到这里，或点击选择文件'}
            </div>
            <div className="dropzone__hint">
              支持 docx、pdf、txt 与图片扫描件，单份不超过 10 MB
              {mode === 'batch' ? '，可一次选多份' : ''}
            </div>
            <input
              ref={inputRef}
              type="file"
              className="visually-hidden"
              accept=".docx,.pdf,.txt,.md,image/*"
              multiple={mode === 'batch'}
              onChange={onPick}
            />
          </div>

          {mode === 'batch' ? (
            <>
              <div className="import__batchfiles">
                <div className="import__paste-head">
                  <span className="field__label">待导入简历（{batchFiles.length} 份）</span>
                  {batchFiles.length > 0 ? (
                    <button
                      className="link-btn"
                      type="button"
                      onClick={() => {
                        setBatchFiles([])
                        setBatchDone(false)
                        setBatchResults([])
                      }}
                    >
                      清空
                    </button>
                  ) : null}
                </div>
                {batchFiles.length === 0 ? (
                  <div className="small muted">还没有选择文件。可多选，或把一个文件夹里的简历一起拖进来。</div>
                ) : (
                  <ul className="batchfiles">
                    {batchFiles.map((f, i) => (
                      <li className="batchfile" key={`${f.name}:${f.size}:${i}`}>
                        <IconDoc width={14} height={14} />
                        <span className="batchfile__name">{f.name}</span>
                        <span className="small muted num">{(f.size / 1024).toFixed(0)} KB</span>
                        <button
                          className="link-btn"
                          type="button"
                          aria-label={`移除 ${f.name}`}
                          onClick={() => removeBatchFile(i)}
                        >
                          <IconClose width={12} height={12} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="import__actions">
                <span className="small muted">
                  {batchRunning
                    ? `正在导入 ${batchProgress.done}/${batchProgress.total}…`
                    : `分 ${Math.max(1, Math.ceil(batchFiles.length / BATCH_CHUNK))} 批发送，每批 ${BATCH_CHUNK} 份`}
                </span>
                <button
                  className="btn btn--primary"
                  type="button"
                  onClick={() => void runBatch()}
                  disabled={batchRunning || batchFiles.length === 0}
                >
                  <IconSpark />
                  {batchRunning ? '导入中…' : '开始批量导入'}
                </button>
              </div>

              <div className="import__batchnote">
                批量导入<b>不设定岗</b>：入库后部门、岗位、职级都是空的，在人才档案里逐份补全即可。
              </div>

              {batchResults.length > 0 ? (
                <div className="import__ok" role="status">
                  <IconCheck />
                  已处理 {batchResults.length} / {batchProgress.total} 份
                  {batchDone ? '，导入完成' : ''}
                </div>
              ) : null}
            </>
          ) : (
            <>
              {fileName ? (
                <div className="import__file">
                  <IconDoc width={15} height={15} />
                  <span className="import__file-name">{fileName}</span>
                  <button
                    className="link-btn"
                    type="button"
                    onClick={() => {
                      setFileName('')
                      if (inputRef.current) inputRef.current.value = ''
                    }}
                  >
                    移除
                  </button>
                </div>
              ) : null}

              <div className="import__paste">
                <div className="import__paste-head">
                  <span className="field__label">粘贴简历文本</span>
                  <span className="small muted">纯文本解析最稳定</span>
                </div>
                <textarea
                  className="textarea import__textarea"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="把简历正文粘贴到这里，例如：姓名、年龄、学历、毕业院校、专业、工作年限、项目经历与技能清单……"
                />
                <div className="import__actions">
                  <span className="small muted num">{text.length} 字</span>
                  <button
                    className="btn btn--primary"
                    type="button"
                    onClick={() => void runParse()}
                    disabled={parsing || (!text.trim() && !fileName)}
                  >
                    <IconSpark />
                    {parsing ? '解析中…' : '开始解析'}
                  </button>
                </div>
              </div>
            </>
          )}

          {/* 分步进度：解析中跑本地动画；若后端返回 steps 则按真实节点渲染并保留轨迹 */}
          {parsing || (result && result.steps.length > 0) ? (
            <div className="import__steps">
              <div className="import__steps-label">{parsing ? '解析流程' : '解析轨迹'}</div>
              <ol className="step-list">
                {steps.map((name, i) => {
                  const fromServer = (result?.steps.length ?? 0) > 0
                  const done = fromServer ? !parsing : i < activeStep
                  const active = parsing && !fromServer && i === activeStep
                  return (
                    <li
                      className={`step-row${done ? ' step-row--done' : ''}${active ? ' step-row--active' : ''}`}
                      key={`${name}-${i}`}
                    >
                      <span className="step-row__index num">
                        {done ? <IconCheck width={11} height={11} /> : i + 1}
                      </span>
                      <span className="step-row__name">{name}</span>
                      <span className="step-row__state">{done ? '已完成' : active ? '进行中' : '等待'}</span>
                    </li>
                  )
                })}
              </ol>
            </div>
          ) : null}

          {error ? (
            <div className="import__error" role="alert">
              {error}
            </div>
          ) : null}
          {savedMsg ? (
            <div className="import__ok" role="status">
              <IconCheck />
              {savedMsg}
            </div>
          ) : null}
        </section>

        {/* ---------- 右：解析结果 / 批量导入结果 ---------- */}
        <section className="import__right">
          {mode === 'batch' ? (
            <>
              <div className="import__right-head">
                <div>
                  <div className="panel__title">批量导入结果</div>
                  <div className="panel__desc">
                    {batchDone
                      ? '入库完成；重复与失败的需要人工处理'
                      : batchRunning
                        ? '逐份处理中…'
                        : '选择文件后开始导入'}
                  </div>
                </div>
              </div>
              <div className="import__right-body">
                {batchResults.length === 0 ? (
                  <Empty>批量导入的逐份结果会出现在这里。</Empty>
                ) : (
                  <>
                    <div className="import__batchsum">
                      <span>
                        已处理 <b className="num">{batchResults.length}</b> / {batchProgress.total} 份
                      </span>
                      <span className="batchsum__item batchsum__item--ok">
                        入库 <b className="num">{batchResults.filter((r) => r.status === 'success').length}</b>
                      </span>
                      <span className="batchsum__item batchsum__item--dup">
                        重复 <b className="num">{batchResults.filter((r) => r.status === 'duplicate').length}</b>
                      </span>
                      <span className="batchsum__item batchsum__item--fail">
                        失败 <b className="num">{batchResults.filter((r) => r.status === 'failed').length}</b>
                      </span>
                    </div>
                    <ul className="batchlist">
                      {batchResults.map((r, i) => {
                        // 提到局部变量：闭包里 TS 不会保留 r.duplicate 的收窄
                        const dupTalentId = r.duplicate?.talent_id
                        return (
                        <li className={`batchrow batchrow--${r.status}`} key={`${r.filename}-${i}`}>
                          <span className="batchrow__icon">
                            {r.status === 'success' ? (
                              <IconCheck width={13} height={13} />
                            ) : r.status === 'duplicate' ? (
                              <IconRefresh width={13} height={13} />
                            ) : (
                              <IconClose width={13} height={13} />
                            )}
                          </span>
                          <div className="batchrow__main">
                            <div className="batchrow__name">{r.filename}</div>
                            <div className="batchrow__msg">
                              {r.status === 'success' ? `已入库：${r.name || '未命名'}` : null}
                              {r.status === 'duplicate'
                                ? `${r.reason || '重复'}${
                                    r.duplicate?.name
                                      ? `（已有档案：${r.duplicate.name}${
                                          r.duplicate.employee_no ? ` ${r.duplicate.employee_no}` : ''
                                        }）`
                                      : ''
                                  }`
                                : null}
                              {r.status === 'failed' ? r.error || '导入失败' : null}
                            </div>
                          </div>
                          {r.status === 'success' && r.talent_id ? (
                            <button
                              className="link-btn"
                              type="button"
                              onClick={() => nav(`/talents/${r.talent_id}`)}
                            >
                              去档案补定岗
                            </button>
                          ) : null}
                          {r.status === 'duplicate' && dupTalentId ? (
                            <button
                              className="link-btn"
                              type="button"
                              onClick={() => nav(`/talents/${dupTalentId}`)}
                            >
                              查看已有档案
                            </button>
                          ) : null}
                        </li>
                        )
                      })}
                    </ul>
                    {batchDone ? (
                      <div className="import__batchnote">
                        重复的没有建新档案，请到已有档案里核对；失败的修正文件后可重新导入。
                      </div>
                    ) : null}
                  </>
                )}
              </div>
            </>
          ) : (
            <>
              <div className="import__right-head">
                <div>
                  <div className="panel__title">解析结果</div>
                  <div className="panel__desc">核对字段后确认入库</div>
                </div>
                {result ? (
                  <button className="btn btn--ghost btn--sm" onClick={() => void runParse()} type="button">
                    <IconRefresh />
                    重新解析
                  </button>
                ) : null}
              </div>

              {parsing ? (
                <div className="import__right-body">
                  <Loading rows={6} />
                </div>
          ) : !result ? (
            <div className="import__right-body">
              <Empty>上传或粘贴一份简历，解析结果会出现在这里。</Empty>
            </div>
          ) : (
            <div className="import__right-body">
              {/* 解析模式与被忽略的提示（让用户知道 AI 到底做了什么） */}
              {result.mode ? (
                <div className="small muted" style={{ marginBottom: 10 }}>
                  解析方式：
                  {result.mode === 'agent'
                    ? 'AI Agent（LLM + 规则融合）'
                    : result.mode === 'local_fallback'
                      ? '本地规则引擎（LLM 不可用时降级）'
                      : result.mode}
                </div>
              ) : null}
              {result.warnings.length > 0 ? (
                <div className="import__warn" style={{ marginBottom: 12 }}>
                  {result.warnings.map((w) => (
                    <div key={w}>· {w}</div>
                  ))}
                </div>
              ) : null}
              {!result.fields.name ? (
                <div className="import__warn" style={{ marginBottom: 12 }}>
                  · 这份简历未识别到姓名，请补全后再确认入库。
                </div>
              ) : null}

              {/* 结构化字段 */}
              <div className="kv-grid">
                {[
                  ['姓名', result.fields.name],
                  ['年龄', result.fields.age],
                  ['学历', result.fields.education],
                  ['毕业院校', result.fields.school],
                  ['专业', result.fields.major],
                  ['工作年限', result.fields.work_years ? `${result.fields.work_years} 年` : ''],
                ].map(([k, v]) => (
                  <div className="kv" key={k}>
                    <div className="kv__key">{k}</div>
                    <div className={`kv__value${v ? '' : ' kv__value--empty'}`}>{v || '–'}</div>
                  </div>
                ))}
              </div>

              <div className="import__section">
                <div className="import__section-label">
                  技能标签
                  <span className="small muted num" style={{ marginLeft: 6 }}>
                    {result.fields.skills.length}
                  </span>
                </div>
                {result.fields.skills.length === 0 ? (
                  <div className="small muted">未识别到技能，可确认入库后手工补充。</div>
                ) : (
                  <div className="import__chips">
                    {result.fields.skills.map((s) => (
                      <span className="tag-chip" key={s}>
                        {s}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="import__section">
                <div className="import__section-label">
                  AI 生成标签
                  <span className="small muted num" style={{ marginLeft: 6 }}>
                    {result.tags.length}
                  </span>
                </div>
                {result.tags.length === 0 ? (
                  <div className="small muted">暂未生成能力标签。</div>
                ) : (
                  <div className="import__chips">
                    {result.tags.map((t) => (
                      <Pill key={`${t.category}-${t.name}`} tone="info">
                        {t.name}
                      </Pill>
                    ))}
                  </div>
                )}
              </div>

              {/* 查重 */}
              <div className="import__section">
                <div className="import__section-label">查重结果</div>
                {dupCount === 0 ? (
                  <div className="import__dup-clear">
                    <IconCheck />
                    未发现高相似度档案，可以放心入库。
                  </div>
                ) : (
                  <>
                    <div className="import__dup-warn">
                      发现 <span className="num">{dupCount}</span> 份相似档案，入库前请先确认是否重复录入。
                    </div>
                    <ul className="dup-list">
                      {result.duplicates.map((d, i) => (
                        <li className="dup-row" key={`${d.name}-${i}`}>
                          <span className="dup-row__name">{d.name}</span>
                          {d.employee_no ? <span className="dup-row__no mono">{d.employee_no}</span> : null}
                          <span className="dup-row__score num">相似度 {(d.similarity <= 1 ? d.similarity * 100 : d.similarity).toFixed(1)}%</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </div>

              {/* 定岗：入库这一刻把部门 / 岗位 / 职级定下来 */}
              <div className="import__section">
                <div className="import__section-label">定岗（可留空，入库后也能在人才档案里改）</div>
                <div className="import__assign">
                  <SearchSelect
                    value={deptId}
                    options={depts.map((d) => ({ value: String(d.id), label: d.name, hint: d.short_name }))}
                    onChange={(v) => {
                      setDeptId(v)
                      // 换部门时岗位选择大概率失效，清掉避免出现「A 部门 + B 部门岗位」
                      setPositionId('')
                    }}
                    placeholder="输入部门名称搜索"
                    emptyText="没有匹配的部门"
                  />
                  <SearchSelect
                    value={positionId}
                    options={positions
                      .filter((p) => !deptId || String(p.dept_id ?? '') === deptId)
                      .map((p) => ({
                        value: String(p.id),
                        label: p.name,
                        hint: deptId ? p.job_family : p.dept_name,
                      }))}
                    onChange={setPositionId}
                    placeholder={deptId ? '输入岗位名称搜索' : '先选部门，或直接搜索全部岗位'}
                    emptyText="没有匹配的岗位"
                  />
                  <div className="import__assign-level">
                    <input
                      className="input"
                      list="import-level-list"
                      value={level}
                      onChange={(e) => setLevel(e.target.value)}
                      placeholder="职级，如 P6"
                    />
                    <datalist id="import-level-list">
                      {LEVEL_SUGGESTIONS.map((l) => (
                        <option key={l} value={l} />
                      ))}
                    </datalist>
                  </div>
                </div>
                <div className="small muted">
                  部门与岗位支持输入搜索；职级可手输。不填也能入库，之后在人才档案里随时调整升降级。
                </div>
              </div>

              <div className="import__confirm">
                <button className="btn btn--primary" onClick={() => void confirmSave()} disabled={saving} type="button">
                  {saving ? '入库中…' : '确认入库'}
                </button>
                <button
                  className="btn"
                  type="button"
                  onClick={() => {
                    setResult(null)
                    setText('')
                    setFileName('')
                  }}
                >
                  舍弃
                </button>
                <span className="small muted">入库后可继续补全部门、岗位与职级。</span>
              </div>
            </div>
          )}
            </>
          )}
        </section>
      </div>
    </>
  )
}
