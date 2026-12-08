import { useCallback, useEffect, useMemo, useState } from 'react'
import { Empty, Loading, PageHeader, Panel, Pill } from '../components/ui'
import { useAuth } from '../store/auth'
import { aiApi } from '../api/modules'
import type { SkillDef } from '../types'

const CATEGORY_ZH: Record<string, string> = {
  ai: '智能能力',
  business: '业务能力',
  data: '数据能力',
  notify: '通知触达',
  system: '系统能力',
}

const TRIGGERS: { key: string; label: string; desc: string }[] = [
  { key: 'manual', label: '手动触发', desc: '在工作台点击运行' },
  { key: 'event', label: '事件触发', desc: '业务事件发生时自动执行' },
  { key: 'timer', label: '定时触发', desc: '按 Cron 周期执行' },
  { key: 'api', label: '接口触发', desc: '由外部系统调用' },
]

type StepStatus = 'idle' | 'running' | 'success' | 'failed'

interface FlowStep {
  id: string
  skill: SkillDef
  params: string
  condition: string
  retries: number
  status: StepStatus
  output?: string
  error?: string
  durationMs?: number
}

const STEP_LABEL: Record<StepStatus, string> = {
  idle: '待执行',
  running: '执行中',
  success: '成功',
  failed: '失败',
}

const stepTone = (s: StepStatus): 'positive' | 'negative' | 'info' | undefined => {
  if (s === 'success') return 'positive'
  if (s === 'failed') return 'negative'
  if (s === 'running') return 'info'
  return undefined
}

const pretty = (v: unknown): string => {
  try {
    return JSON.stringify(v, null, 2)
  } catch {
    return String(v)
  }
}

let stepSeq = 0

export default function Skills() {
  // 权限与后端对齐：保存编排 POST /ai/flows 要 ai:admin，运行要 ai:use。
  // 无 ai:admin 的账号降级为只读——能看技能库、能跑已有流程，不能改编排。
  const { hasPerm } = useAuth()
  const canManage = hasPerm('ai:admin')
  const canRun = hasPerm('ai:use')
  const [skills, setSkills] = useState<SkillDef[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [trigger, setTrigger] = useState('manual')
  const [steps, setSteps] = useState<FlowStep[]>([])
  const [flowName, setFlowName] = useState('人才画像增强流程')
  const [saveBusy, setSaveBusy] = useState(false)
  const [runBusy, setRunBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [runError, setRunError] = useState('')
  const [expanded, setExpanded] = useState<string | null>(null)
  const [category, setCategory] = useState<string>('all')

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const list = await aiApi.skills()
      setSkills(Array.isArray(list) ? list : [])
      setState('ready')
    } catch (e) {
      setError(e instanceof Error ? e.message : '技能组件加载失败')
      setState('error')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const grouped = useMemo(() => {
    const map = new Map<string, SkillDef[]>()
    for (const s of skills) {
      const key = s.category || 'other'
      if (!map.has(key)) map.set(key, [])
      map.get(key)?.push(s)
    }
    return Array.from(map.entries())
  }, [skills])

  const visibleGroups = useMemo(
    () => (category === 'all' ? grouped : grouped.filter(([k]) => k === category)),
    [grouped, category],
  )

  const addStep = (skill: SkillDef) => {
    const init: Record<string, unknown> = {}
    for (const i of skill.inputs ?? []) init[i.name] = ''
    setSteps((prev) => [
      ...prev,
      {
        id: `s${Date.now()}_${stepSeq++}`,
        skill,
        params: JSON.stringify(init, null, 2),
        condition: '',
        retries: 1,
        status: 'idle',
      },
    ])
    setNotice('')
  }

  const removeStep = (id: string) => setSteps((prev) => prev.filter((s) => s.id !== id))

  const moveStep = (id: string, dir: -1 | 1) => {
    setSteps((prev) => {
      const i = prev.findIndex((s) => s.id === id)
      const j = i + dir
      if (i < 0 || j < 0 || j >= prev.length) return prev
      const next = [...prev]
      ;[next[i], next[j]] = [next[j], next[i]]
      return next
    })
  }

  const patchStep = (id: string, patch: Partial<FlowStep>) =>
    setSteps((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s)))

  const saveFlow = async () => {
    if (steps.length === 0) {
      setRunError('先添加至少一个步骤再保存')
      return
    }
    setSaveBusy(true)
    setRunError('')
    try {
      await aiApi.saveFlow({
        name: flowName,
        trigger_type: trigger,
        nodes: steps.map((s, i) => ({
          node_key: `${s.skill.name}_${i + 1}`,
          node_type: 'skill',
          skill_code: s.skill.name,
          sort_order: i,
          params: safeParse(s.params),
          condition: s.condition || undefined,
          retry_policy: { max_retries: s.retries },
        })),
        edges: steps.slice(1).map((s, i) => ({
          source: `${steps[i].skill.name}_${i + 1}`,
          target: `${s.skill.name}_${i + 2}`,
        })),
      })
      setNotice('编排已保存，触发方式生效后可被调度。')
    } catch (e) {
      setRunError(e instanceof Error ? e.message : '保存失败')
    } finally {
      setSaveBusy(false)
    }
  }

  const runFlow = async () => {
    if (steps.length === 0) {
      setRunError('编排为空，先从左侧添加技能组件')
      return
    }
    setRunBusy(true)
    setRunError('')
    setNotice('')
    // 逐步串行调用
    for (const step of steps) {
      patchStep(step.id, { status: 'running', output: undefined, error: undefined })
      const started = Date.now()
      let attempt = 0
      let ok = false
      let lastErr = ''
      let output: unknown = null
      while (attempt <= step.retries && !ok) {
        attempt += 1
        try {
          const args = safeParse(step.params)
          output = await aiApi.runSkill(step.skill.name, args)
          ok = true
        } catch (e) {
          lastErr = e instanceof Error ? e.message : '执行失败'
        }
      }
      if (ok) {
        patchStep(step.id, {
          status: 'success',
          output: pretty(output),
          durationMs: Date.now() - started,
        })
      } else {
        patchStep(step.id, {
          status: 'failed',
          error: lastErr,
          durationMs: Date.now() - started,
        })
        setRunError(`步骤「${step.skill.title}」执行失败：${lastErr}`)
        break
      }
    }
    setRunBusy(false)
  }

  const runStats = useMemo(() => {
    const ok = steps.filter((s) => s.status === 'success').length
    const total = steps.reduce((sum, s) => sum + (s.durationMs ?? 0), 0)
    return { ok, total: steps.length, ms: total }
  }, [steps])

  return (
    <>
      <PageHeader
        title="Skills 编排"
        sub={
          state === 'ready'
            ? `${skills.length} 个技能组件 · 当前流程 ${steps.length} 步 · 支持串行执行与失败重试`
            : '把可复用的技能组件拼成一条业务流程'
        }
        actions={
          <>
            <button className="btn" onClick={() => void load()}>
              刷新
            </button>
            <button
              className="btn"
              onClick={() => void saveFlow()}
              disabled={saveBusy || steps.length === 0 || !canManage}
              title={canManage ? '保存当前编排' : '需要 AI 中台管理权限（ai:admin）'}
            >
              {saveBusy ? '保存中…' : '保存编排'}
            </button>
            <button
              className="btn btn--primary"
              onClick={() => void runFlow()}
              disabled={runBusy || steps.length === 0 || !canRun}
              title={canRun ? '运行当前编排' : '需要 AI 使用权限（ai:use）'}
            >
              {runBusy ? '执行中…' : '运行编排'}
            </button>
          </>
        }
      />

      {!canManage ? (
        <p className="small muted" style={{ marginBottom: 12 }}>
          当前账号为只读：可以查看技能库、运行已有流程；编排与保存需要 AI 中台管理权限（ai:admin）。
        </p>
      ) : null}

      <Panel style={{ marginBottom: 20 }}>
        <div className="row" style={{ gap: 20, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <label className="field" style={{ minWidth: 240 }}>
            <span className="field__label">流程名称</span>
            <input
              className="input"
              value={flowName}
              onChange={(e) => setFlowName(e.target.value)}
              disabled={!canManage}
            />
          </label>
          <div className="field">
            <span className="field__label">触发方式</span>
            <div className="segmented" role="tablist" aria-label="触发方式">
              {TRIGGERS.map((t) => (
                <button
                  key={t.key}
                  role="tab"
                  aria-selected={trigger === t.key}
                  className={`segmented__item${trigger === t.key ? ' segmented__item--active' : ''}`}
                  onClick={() => setTrigger(t.key)}
                  title={t.desc}
                  disabled={!canManage}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>
          <div className="small muted" style={{ marginLeft: 'auto', lineHeight: 1.6 }}>
            {TRIGGERS.find((t) => t.key === trigger)?.desc}
            <br />
            执行结果：{runStats.ok} / {runStats.total} 步成功 · 累计{' '}
            <span className="num">{runStats.ms}</span> ms
          </div>
        </div>
      </Panel>

      {notice ? (
        <div className="panel panel--raised" style={{ padding: '10px 14px', marginBottom: 16, fontSize: 13 }}>
          {notice}
        </div>
      ) : null}
      {runError ? (
        <div
          className="panel panel--raised"
          style={{ padding: '10px 14px', marginBottom: 16, fontSize: 13, color: 'var(--negative)' }}
          role="alert"
        >
          {runError}
        </div>
      ) : null}

      {state === 'loading' ? (
        <Panel title="技能组件库">
          <Loading rows={5} />
        </Panel>
      ) : null}

      {state === 'error' ? (
        <Panel title="技能组件库">
          <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 12, alignItems: 'center' }}>
            <span>{error || '加载失败'}</span>
            <button className="btn btn--sm" onClick={() => void load()}>
              重试
            </button>
          </div>
        </Panel>
      ) : null}

      {state === 'ready' ? (
        <div className="grid" style={{ gridTemplateColumns: '340px minmax(0, 1fr)', gap: 24, alignItems: 'start' }}>
          {/* 左：技能组件库 */}
          <Panel title="技能组件库" desc="按分类分组，点击加入流程" flush>
            <div style={{ padding: '8px 16px 4px' }}>
              <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
                <button
                  className={`segmented__item${category === 'all' ? ' segmented__item--active' : ''}`}
                  onClick={() => setCategory('all')}
                >
                  全部
                </button>
                {grouped.map(([k]) => (
                  <button
                    key={k}
                    className={`segmented__item${category === k ? ' segmented__item--active' : ''}`}
                    onClick={() => setCategory(k)}
                  >
                    {CATEGORY_ZH[k] ?? k}
                  </button>
                ))}
              </div>
            </div>
            <div style={{ maxHeight: 'calc(100vh - 360px)', overflowY: 'auto', padding: '8px 16px 16px' }}>
              {skills.length === 0 ? (
                <Empty>技能库为空，先在中台注册技能组件。</Empty>
              ) : (
                <div className="stack" style={{ gap: 18 }}>
                  {visibleGroups.map(([cat, list]) => (
                    <div key={cat}>
                      <div className="muted small" style={{ marginBottom: 6 }}>
                        {CATEGORY_ZH[cat] ?? cat} · {list.length}
                      </div>
                      <ul className="stack" style={{ gap: 8 }}>
                        {list.map((s) => (
                          <li
                            key={s.name}
                            className="panel"
                            style={{ padding: '10px 12px', background: 'var(--surface)' }}
                          >
                            <div className="row" style={{ alignItems: 'flex-start', gap: 8 }}>
                              <div style={{ minWidth: 0, flex: 1 }}>
                                <div className="row" style={{ gap: 6 }}>
                                  <span style={{ fontSize: 13, fontWeight: 500 }}>{s.title || s.name}</span>
                                  {s.enabled ? null : <Pill>停用</Pill>}
                                </div>
                                <div className="small muted mono" style={{ fontSize: 10.5 }}>
                                  {s.name}
                                </div>
                                <p className="small muted" style={{ marginTop: 4, lineHeight: 1.5 }}>
                                  {s.description || '暂无说明'}
                                </p>
                                <div className="row small muted" style={{ gap: 10, marginTop: 4 }}>
                                  <span className="num">入参 {s.inputs?.length ?? 0}</span>
                                  <span className="num">出参 {s.outputs?.length ?? 0}</span>
                                </div>
                              </div>
                              <button
                                className="btn btn--sm"
                                onClick={() => addStep(s)}
                                disabled={!s.enabled || !canManage}
                                title={
                                  !canManage
                                    ? '需要 AI 中台管理权限（ai:admin）'
                                    : s.enabled
                                      ? '添加到流程末尾'
                                      : '该技能已停用'
                                }
                              >
                                添加
                              </button>
                            </div>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Panel>

          {/* 右：编排画布 */}
          <Panel
            title="编排画布"
            desc="纵向串行步骤：上一步的输出可作为下一步入参"
            action={
              steps.length > 0 ? (
                <button className="link-btn" onClick={() => setSteps([])}>
                  清空流程
                </button>
              ) : null
            }
            flush
          >
            <div style={{ padding: '8px 16px 16px' }}>
              {steps.length === 0 ? (
                <Empty>画布为空：从左侧技能库点「添加」，步骤会按顺序串行执行。</Empty>
              ) : (
                <ol className="stack" style={{ gap: 0 }}>
                  {steps.map((s, i) => (
                    <li key={s.id} style={{ position: 'relative', paddingBottom: 12 }}>
                      {i < steps.length - 1 ? (
                        <span
                          aria-hidden="true"
                          style={{
                            position: 'absolute',
                            left: 13,
                            top: 34,
                            bottom: 0,
                            width: 1,
                            background: 'var(--border)',
                          }}
                        />
                      ) : null}
                      <div className="row" style={{ gap: 10, alignItems: 'flex-start' }}>
                        <span
                          className="num mono"
                          style={{
                            flex: 'none',
                            width: 26,
                            height: 26,
                            display: 'inline-flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            fontSize: 11,
                            borderRadius: 'var(--radius-control)',
                            border: '1px solid var(--border)',
                            background: 'var(--raised)',
                            color: 'var(--muted)',
                            marginTop: 2,
                          }}
                        >
                          {i + 1}
                        </span>
                        <div className="panel" style={{ flex: 1, minWidth: 0, padding: '10px 12px' }}>
                          <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
                            <span style={{ fontSize: 13, fontWeight: 500 }}>{s.skill.title || s.skill.name}</span>
                            <span className="mono small muted" style={{ fontSize: 10.5 }}>
                              {s.skill.name}
                            </span>
                            <Pill tone={stepTone(s.status)}>{STEP_LABEL[s.status]}</Pill>
                            {typeof s.durationMs === 'number' ? (
                              <span className="num small muted">{s.durationMs} ms</span>
                            ) : null}
                            <div className="row" style={{ marginLeft: 'auto', gap: 4 }}>
                              <button
                                className="link-btn"
                                onClick={() => moveStep(s.id, -1)}
                                disabled={i === 0 || !canManage}
                                title="上移"
                              >
                                上移
                              </button>
                              <button
                                className="link-btn"
                                onClick={() => moveStep(s.id, 1)}
                                disabled={i === steps.length - 1 || !canManage}
                                title="下移"
                              >
                                下移
                              </button>
                              <button
                                className="link-btn"
                                onClick={() => removeStep(s.id)}
                                disabled={!canManage}
                                title="移除"
                              >
                                移除
                              </button>
                            </div>
                          </div>

                          <div className="grid grid--2" style={{ gap: 12, marginTop: 10 }}>
                            <label className="field">
                              <span className="field__label small">参数（JSON）</span>
                              <textarea
                                className="textarea mono"
                                style={{ minHeight: 90, fontSize: 11.5 }}
                                value={s.params}
                                onChange={(e) => patchStep(s.id, { params: e.target.value })}
                                spellCheck={false}
                                disabled={!canManage}
                              />
                            </label>
                            <div className="stack" style={{ gap: 10 }}>
                              <label className="field">
                                <span className="field__label small">条件表达式（可选）</span>
                                <input
                                  className="input mono"
                                  style={{ fontSize: 11.5 }}
                                  value={s.condition}
                                  onChange={(e) => patchStep(s.id, { condition: e.target.value })}
                                  placeholder="如 score > 80"
                                  disabled={!canManage}
                                />
                              </label>
                              <label className="field">
                                <span className="field__label small">失败重试次数</span>
                                <select
                                  className="select"
                                  value={s.retries}
                                  onChange={(e) => patchStep(s.id, { retries: Number(e.target.value) })}
                                  disabled={!canManage}
                                >
                                  {[0, 1, 2, 3].map((n) => (
                                    <option key={n} value={n}>
                                      {n} 次
                                    </option>
                                  ))}
                                </select>
                              </label>
                              {s.skill.inputs?.length ? (
                                <div className="small muted" style={{ lineHeight: 1.6 }}>
                                  入参：
                                  {s.skill.inputs.map((i) => (
                                    <span key={i.name} className="mono" style={{ marginLeft: 4 }}>
                                      {i.name}
                                      {i.required ? '*' : ''}
                                    </span>
                                  ))}
                                </div>
                              ) : null}
                            </div>
                          </div>

                          {s.status !== 'idle' ? (
                            <div style={{ marginTop: 8 }}>
                              <button
                                className="link-btn"
                                style={{ fontSize: 12 }}
                                onClick={() => setExpanded((cur) => (cur === s.id ? null : s.id))}
                                aria-expanded={expanded === s.id}
                              >
                                {expanded === s.id ? '收起输出' : '查看输出'}
                              </button>
                              {expanded === s.id ? (
                                s.error ? (
                                  <div className="small" style={{ color: 'var(--negative)', marginTop: 6 }}>
                                    {s.error}
                                  </div>
                                ) : (
                                  <pre
                                    className="mono"
                                    style={{
                                      marginTop: 6,
                                      padding: '10px 12px',
                                      background: 'var(--raised)',
                                      borderRadius: 'var(--radius-control)',
                                      fontSize: 11,
                                      lineHeight: 1.6,
                                      color: 'var(--muted)',
                                      maxHeight: 200,
                                      overflow: 'auto',
                                    }}
                                  >
                                    {s.output ?? '（无输出）'}
                                  </pre>
                                )
                              ) : null}
                            </div>
                          ) : null}
                        </div>
                      </div>
                    </li>
                  ))}
                </ol>
              )}

              {steps.length > 0 ? (
                <div className="row" style={{ marginTop: 16, gap: 8 }}>
                  <button
                    className="btn"
                    onClick={() => void saveFlow()}
                    disabled={saveBusy || !canManage}
                    title={canManage ? '保存为流程' : '需要 AI 中台管理权限（ai:admin）'}
                  >
                    {saveBusy ? '保存中…' : '保存为流程'}
                  </button>
                  <button
                    className="btn btn--primary"
                    onClick={() => void runFlow()}
                    disabled={runBusy || !canRun}
                    title={canRun ? '运行当前编排' : '需要 AI 使用权限（ai:use）'}
                  >
                    {runBusy ? '执行中…' : '运行编排'}
                  </button>
                  <span className="small muted" style={{ marginLeft: 'auto' }}>
                    串行执行 · 失败按设定次数重试 · 任一步失败即中断
                  </span>
                </div>
              ) : null}
            </div>
          </Panel>
        </div>
      ) : null}
    </>
  )
}

function safeParse(text: string): Record<string, unknown> {
  try {
    const v: unknown = JSON.parse(text || '{}')
    if (typeof v === 'object' && v !== null && !Array.isArray(v)) return v as Record<string, unknown>
    return {}
  } catch {
    return {}
  }
}
