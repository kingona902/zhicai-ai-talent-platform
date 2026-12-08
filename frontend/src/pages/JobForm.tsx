import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Empty, Loading, Panel } from '../components/ui'
import { matchApi, orgApi } from '../api/service'
import type { Department, JobRequirement, MatchRules, ParsedJob } from '../types'

/**
 * 新建 / 调整岗位需求（B 方案：匹配规则文档驱动 + 保存前人工确认）。
 *
 * 两步走：① 上传 JD 文档或粘贴文本 → 解析出规则；② 规则确认面板
 * （硬性条件、必须/加分技能、五维权重与来源）可改后保存。
 * 改过的权重来源记 manual，没改的保留文档/默认档标记。
 */

const EDU_OPTIONS: Array<[string, string]> = [
  ['', '不限'],
  ['high_school', '高中'],
  ['college', '大专'],
  ['bachelor', '本科'],
  ['master', '硕士'],
  ['doctor', '博士'],
]

const LEVEL_OPTIONS = ['', 'P4', 'P5', 'P6', 'P7', 'P8', 'P9', 'M1', 'M2', 'M3']

const FAMILY_ZH: Record<string, string> = {
  tech: '技术族',
  management: '管理族',
  general: '通用族',
}

const SOURCE_ZH: Record<string, string> = {
  doc: '文档指定',
  family_default: '岗位族默认档',
  manual: '人工设定',
}

const DIMS: Array<[string, string]> = [
  ['skill', '技能'],
  ['experience', '经验'],
  ['education', '学历'],
  ['potential', '潜力'],
  ['performance', '绩效'],
]

function emptyRules(): MatchRules {
  return {
    hard: { education_min: '', experience_min: 0, level: '' },
    must_skills: [],
    preferred_skills: [],
    dimension_weights: {},
    weight_source: 'family_default',
    family: 'general',
    emphasized_dims: [],
  }
}

interface Props {
  job: JobRequirement | null
  onClose: () => void
  onSaved: (job: JobRequirement) => void
}

export default function JobForm({ job, onClose, onSaved }: Props) {
  const isEdit = job !== null
  const [depts, setDepts] = useState<Department[]>([])
  const [title, setTitle] = useState(job?.title ?? '')
  const [deptId, setDeptId] = useState<number | ''>(job?.dept_id ?? '')
  const [level, setLevel] = useState(job?.level ?? '')
  const [headcount, setHeadcount] = useState(job?.headcount ?? 1)
  const [tab, setTab] = useState<'upload' | 'text'>('upload')
  const [file, setFile] = useState<File | null>(null)
  const [jdText, setJdText] = useState(job?.jd_text ?? '')
  const [parsing, setParsing] = useState(false)
  const [parseMsg, setParseMsg] = useState('')
  const [rules, setRules] = useState<MatchRules>(emptyRules())
  const [touched, setTouched] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    void orgApi.departments().then(setDepts).catch(() => setDepts([]))
  }, [])

  // 编辑模式：有规则直接用；没有且带 JD 文本的，按文档现派生一份（不落库）
  useEffect(() => {
    if (!job) return
    if (job.match_rules?.dimension_weights && Object.keys(job.match_rules.dimension_weights).length) {
      setRules({ ...emptyRules(), ...job.match_rules })
      return
    }
    if (job.jd_text?.trim()) {
      setParsing(true)
      setParseMsg('该岗位还没有匹配规则，正在按岗位说明书生成…')
      void matchApi
        .parseText({ jd_text: job.jd_text, title: job.title })
        .then((res) => {
          if (res.match_rules) setRules({ ...emptyRules(), ...res.match_rules })
          setParseMsg('已按文档生成默认规则，确认后保存。')
        })
        .catch((e) => setParseMsg(e instanceof Error ? e.message : '规则生成失败，可手动填写'))
        .finally(() => setParsing(false))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const weights = rules.dimension_weights ?? {}
  const weightTotal = useMemo(
    () => DIMS.reduce((sum, [k]) => sum + (Number(weights[k]) || 0), 0),
    [weights],
  )

  const patchRules = (patch: Partial<MatchRules>) => {
    setRules((cur) => ({ ...cur, ...patch }))
    setTouched(true)
  }

  const setWeight = (key: string, value: number) => {
    patchRules({ dimension_weights: { ...weights, [key]: value } })
  }

  const parse = async () => {
    setParsing(true)
    setParseMsg('')
    try {
      let res: ParsedJob
      if (tab === 'upload') {
        if (!file) {
          setParseMsg('请先选择 JD 文档（pdf / docx / txt / md）')
          return
        }
        const form = new FormData()
        form.append('file', file)
        if (title.trim()) form.append('title', title.trim())
        res = await matchApi.parseDoc(form)
      } else {
        if (!jdText.trim()) {
          setParseMsg('请粘贴岗位说明书正文')
          return
        }
        res = await matchApi.parseText({ jd_text: jdText, title: title.trim() })
      }
      setRules({ ...emptyRules(), ...(res.match_rules ?? {}) })
      if (res.jd_text) setJdText(res.jd_text)
      setTouched(false)
      const src = res.match_rules?.weight_source
      setParseMsg(
        `解析完成（${res.mode === 'agent' ? 'AI' : '本地规则'}）· 权重来源：${
          SOURCE_ZH[src ?? ''] ?? '岗位族默认档'
        }${res.match_rules?.emphasized_dims?.length ? `· 文档侧重：${res.match_rules.emphasized_dims.join('、')}` : ''}`,
      )
    } catch (e) {
      setParseMsg(e instanceof Error ? e.message : '解析失败，请重试')
    } finally {
      setParsing(false)
    }
  }

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!title.trim()) {
      setSaveMsg('请填写岗位名称')
      return
    }
    setSaving(true)
    setSaveMsg('')
    try {
      const payload: Record<string, unknown> = {
        title: title.trim(),
        level,
        headcount,
        jd_text: jdText,
        required_skills: rules.must_skills ?? [],
        preferred_skills: rules.preferred_skills ?? [],
        education_min: rules.hard?.education_min ?? '',
        experience_min: rules.hard?.experience_min ?? 0,
        match_rules: {
          ...rules,
          weight_source: touched ? 'manual' : (rules.weight_source ?? 'family_default'),
        },
      }
      if (deptId !== '') payload.dept_id = deptId
      const saved = isEdit
        ? await matchApi.updateJob(job.id, payload)
        : await matchApi.createJob(payload)
      onSaved(saved)
    } catch (e) {
      setSaveMsg(e instanceof Error ? e.message : '保存失败，请重试')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Panel
      title={isEdit ? `调整匹配规则 · ${job.title}` : '新建岗位需求'}
      desc="上传 JD 文档或粘贴文本 → 解析规则 → 确认保存。权重没写就看岗位族默认档，改了记「人工设定」。"
    >
      <form className="stack" style={{ gap: 18 }} onSubmit={save}>
        <div className="jobform__grid">
          <label className="jobform__field">
            <span className="jobform__label">岗位名称 *</span>
            <input
              className="input"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="如：数据工程师"
              maxLength={128}
            />
          </label>
          <label className="jobform__field">
            <span className="jobform__label">所属部门</span>
            <select
              className="select"
              value={deptId}
              onChange={(e) => setDeptId(e.target.value ? Number(e.target.value) : '')}
            >
              <option value="">未指定</option>
              {depts.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>
          <label className="jobform__field">
            <span className="jobform__label">职级</span>
            <select className="select" value={level} onChange={(e) => setLevel(e.target.value)}>
              {LEVEL_OPTIONS.map((lv) => (
                <option key={lv} value={lv}>
                  {lv || '未指定'}
                </option>
              ))}
            </select>
          </label>
          <label className="jobform__field">
            <span className="jobform__label">招聘人数</span>
            <input
              className="input num"
              type="number"
              min={1}
              value={headcount}
              onChange={(e) => setHeadcount(Math.max(1, Number(e.target.value) || 1))}
            />
          </label>
        </div>

        {!isEdit ? (
          <div className="stack" style={{ gap: 12 }}>
            <div className="tabs">
              <button
                type="button"
                className={`tabs__item${tab === 'upload' ? ' tabs__item--active' : ''}`}
                onClick={() => setTab('upload')}
              >
                上传 JD 文档
              </button>
              <button
                type="button"
                className={`tabs__item${tab === 'text' ? ' tabs__item--active' : ''}`}
                onClick={() => setTab('text')}
              >
                粘贴 JD 文本
              </button>
            </div>
            {tab === 'upload' ? (
              <div className="row" style={{ gap: 10, flexWrap: 'wrap' }}>
                <input
                  ref={fileRef}
                  type="file"
                  accept=".pdf,.docx,.doc,.txt,.md"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />
                <span className="small muted">{file ? file.name : '支持 pdf / docx / txt / md'}</span>
              </div>
            ) : (
              <textarea
                className="input"
                rows={6}
                value={jdText}
                onChange={(e) => setJdText(e.target.value)}
                placeholder="粘贴岗位说明书正文（职责 / 任职要求 / 技能…）"
              />
            )}
            <div className="row" style={{ gap: 10 }}>
              <button type="button" className="btn" onClick={() => void parse()} disabled={parsing}>
                {parsing ? '解析中…' : '解析规则'}
              </button>
              {parseMsg ? <span className="small muted jobform__msg">{parseMsg}</span> : null}
            </div>
          </div>
        ) : null}

        {parsing && isEdit ? <Loading rows={3} /> : null}

        {/* ---------- 规则确认面板 ---------- */}
        <div className="jobform__rules stack" style={{ gap: 16 }}>
          <div className="row" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
            <span style={{ fontWeight: 500 }}>匹配规则</span>
            <span className="row small muted" style={{ gap: 8 }}>
              <span>
                岗位族：
                <select
                  className="select"
                  style={{ width: 96, marginLeft: 4 }}
                  value={rules.family ?? 'general'}
                  onChange={(e) => patchRules({ family: e.target.value })}
                >
                  {Object.entries(FAMILY_ZH).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </span>
              <span className="pill">
                权重来源：
                {touched ? '人工设定' : (SOURCE_ZH[rules.weight_source ?? ''] ?? '岗位族默认档')}
              </span>
            </span>
          </div>

          <div className="jobform__grid jobform__grid--3">
            <label className="jobform__field">
              <span className="jobform__label">最低学历</span>
              <select
                className="select"
                value={rules.hard?.education_min ?? ''}
                onChange={(e) =>
                  patchRules({ hard: { ...rules.hard, education_min: e.target.value } })
                }
              >
                {EDU_OPTIONS.map(([v, label]) => (
                  <option key={v} value={v}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="jobform__field">
              <span className="jobform__label">最低工作年限</span>
              <input
                className="input num"
                type="number"
                min={0}
                value={rules.hard?.experience_min ?? 0}
                onChange={(e) =>
                  patchRules({
                    hard: { ...rules.hard, experience_min: Math.max(0, Number(e.target.value) || 0) },
                  })
                }
              />
            </label>
            <label className="jobform__field">
              <span className="jobform__label">职级要求</span>
              <select
                className="select"
                value={rules.hard?.level ?? ''}
                onChange={(e) => patchRules({ hard: { ...rules.hard, level: e.target.value } })}
              >
                {LEVEL_OPTIONS.map((lv) => (
                  <option key={lv} value={lv}>
                    {lv || '不限'}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="jobform__grid">
            <label className="jobform__field">
              <span className="jobform__label">必须技能（逗号分隔，未命中要扣分）</span>
              <input
                className="input"
                value={(rules.must_skills ?? []).join('，')}
                onChange={(e) =>
                  patchRules({
                    must_skills: e.target.value
                      .split(/[，,；;\n]/)
                      .map((s) => s.trim())
                      .filter(Boolean),
                  })
                }
                placeholder="Python，SQL"
              />
            </label>
            <label className="jobform__field">
              <span className="jobform__label">加分技能（逗号分隔，命中小额加成）</span>
              <input
                className="input"
                value={(rules.preferred_skills ?? []).join('，')}
                onChange={(e) =>
                  patchRules({
                    preferred_skills: e.target.value
                      .split(/[，,；;\n]/)
                      .map((s) => s.trim())
                      .filter(Boolean),
                  })
                }
                placeholder="Spark，Kafka"
              />
            </label>
          </div>

          <div className="stack" style={{ gap: 8 }}>
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <span className="jobform__label">五维权重（保存时自动归一化）</span>
              <span className="jobform__total num">合计 {Math.round(weightTotal * 100)}%</span>
            </div>
            <div className="jobform__weights">
              {DIMS.map(([k, label]) => (
                <label key={k} className="jobform__weight">
                  <span style={{ width: 34, flex: 'none' }}>{label}</span>
                  <input
                    type="range"
                    min={0}
                    max={0.6}
                    step={0.05}
                    value={Number(weights[k]) || 0}
                    onChange={(e) => setWeight(k, Number(e.target.value))}
                  />
                  <span className="num">{Math.round((Number(weights[k]) || 0) * 100)}%</span>
                </label>
              ))}
            </div>
            {rules.emphasized_dims?.length ? (
              <div className="small muted">
                文档侧重：{rules.emphasized_dims.map((d) => DIMS.find(([k]) => k === d)?.[1] ?? d).join('、')}
              </div>
            ) : null}
          </div>
        </div>

        {saveMsg ? (
          <div className="jobform__msg" style={{ color: 'var(--negative)' }} role="alert">
            {saveMsg}
          </div>
        ) : null}

        <div className="row" style={{ gap: 10, justifyContent: 'flex-end' }}>
          <button type="button" className="btn" onClick={onClose}>
            取消
          </button>
          <button type="submit" className="btn btn--primary" disabled={saving}>
            {saving ? '保存中…' : isEdit ? '保存规则' : '创建岗位'}
          </button>
        </div>
      </form>
    </Panel>
  )
}
