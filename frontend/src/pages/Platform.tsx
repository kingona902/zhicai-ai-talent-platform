import { useCallback, useEffect, useMemo, useState } from 'react'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import Chart from '../components/Chart'
import { aiApi } from '../api/modules'
import { knowledgeApi } from '../api/service'
import type { AiCallLog, AiStats, KnowledgeBase, ModelConfig, PromptTemplate } from '../types'

const TABS = [
  { key: 'models', label: '模型接入' },
  { key: 'prompts', label: 'Prompt 模板' },
  { key: 'knowledge', label: '知识库运维' },
  { key: 'apps', label: '应用发布' },
  { key: 'logs', label: '调用日志' },
] as const

type TabKey = (typeof TABS)[number]['key']

interface DifyAppLite {
  id?: number
  code?: string
  name?: string
  app_type?: string
  mode?: string
  status?: string
  call_count?: number
  description?: string
  is_published?: boolean
}

const APP_TYPE_ZH: Record<string, string> = {
  chatbot: '对话助手',
  chat: '对话助手',
  chatflow: '对话流',
  agent: '智能体',
  workflow: '工作流',
  completion: '文本生成',
  text2sql: '问数应用',
}

const TIER_ZH: Record<string, string> = {
  strong: '强推理',
  standard: '通用',
  fast: '轻量',
  embedding: '向量模型',
}

function fmtTime(iso?: string): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

function asArray<T>(raw: unknown): T[] {
  if (Array.isArray(raw)) return raw as T[]
  const obj = raw as { items?: unknown } | null
  if (obj && Array.isArray(obj.items)) return obj.items as T[]
  return []
}

export default function Platform() {
  const [tab, setTab] = useState<TabKey>('models')

  /* ---------- 模型 ---------- */
  const [models, setModels] = useState<ModelConfig[]>([])
  const [modelsState, setModelsState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [modelsError, setModelsError] = useState('')
  const [defaultBusy, setDefaultBusy] = useState<number | null>(null)

  /* ---------- Prompt ---------- */
  const [prompts, setPrompts] = useState<PromptTemplate[]>([])
  const [promptsState, setPromptsState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [promptsError, setPromptsError] = useState('')
  const [promptId, setPromptId] = useState<number | null>(null)
  const [promptDraft, setPromptDraft] = useState('')
  const [promptName, setPromptName] = useState('')
  const [promptBusy, setPromptBusy] = useState(false)
  const [promptNotice, setPromptNotice] = useState('')

  /* ---------- 知识库运维 ---------- */
  const [bases, setBases] = useState<KnowledgeBase[]>([])
  const [basesState, setBasesState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [basesError, setBasesError] = useState('')
  const [kbId, setKbId] = useState<number | null>(null)
  const [chunkForm, setChunkForm] = useState({ chunk_size: '320', chunk_overlap: '60', top_k: '5' })
  const [chunkNotice, setChunkNotice] = useState('')

  /* ---------- 应用 ---------- */
  const [apps, setApps] = useState<DifyAppLite[]>([])
  const [appsState, setAppsState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [appsError, setAppsError] = useState('')

  /* ---------- 日志与统计 ---------- */
  const [logs, setLogs] = useState<AiCallLog[]>([])
  const [stats, setStats] = useState<AiStats | null>(null)
  const [logsState, setLogsState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [logsError, setLogsError] = useState('')

  const loadModels = useCallback(async () => {
    setModelsState('loading')
    setModelsError('')
    try {
      setModels(asArray<ModelConfig>(await aiApi.models()))
      setModelsState('ready')
    } catch (e) {
      setModelsError(e instanceof Error ? e.message : '模型配置加载失败')
      setModelsState('error')
    }
  }, [])

  const loadPrompts = useCallback(async () => {
    setPromptsState('loading')
    setPromptsError('')
    try {
      const list = asArray<PromptTemplate>(await aiApi.prompts())
      setPrompts(list)
      setPromptsState('ready')
      const first = list[0]
      if (first) {
        setPromptId(first.id)
        setPromptDraft(first.content)
        setPromptName(first.name)
      }
    } catch (e) {
      setPromptsError(e instanceof Error ? e.message : 'Prompt 模板加载失败')
      setPromptsState('error')
    }
  }, [])

  const loadBases = useCallback(async () => {
    setBasesState('loading')
    setBasesError('')
    try {
      const list = asArray<KnowledgeBase>(await knowledgeApi.bases())
      setBases(list)
      setBasesState('ready')
      if (!kbId && list[0]) setKbId(list[0].id)
    } catch (e) {
      setBasesError(e instanceof Error ? e.message : '知识库加载失败')
      setBasesState('error')
    }
  }, [kbId])

  const loadApps = useCallback(async () => {
    setAppsState('loading')
    setAppsError('')
    try {
      setApps(asArray<DifyAppLite>(await aiApi.apps()))
      setAppsState('ready')
    } catch (e) {
      setAppsError(e instanceof Error ? e.message : '应用清单加载失败')
      setAppsState('error')
    }
  }, [])

  const loadLogs = useCallback(async () => {
    setLogsState('loading')
    setLogsError('')
    try {
      const [logPage, st] = await Promise.all([aiApi.logs({ page_size: 50 }), aiApi.stats()])
      setLogs(asArray<AiCallLog>(logPage))
      setStats(st)
      setLogsState('ready')
    } catch (e) {
      setLogsError(e instanceof Error ? e.message : '调用日志加载失败')
      setLogsState('error')
    }
  }, [])

  useEffect(() => {
    void loadModels()
  }, [loadModels])

  useEffect(() => {
    if (tab === 'prompts' && promptsState === 'loading') void loadPrompts()
    if (tab === 'knowledge' && basesState === 'loading') void loadBases()
    if (tab === 'apps' && appsState === 'loading') void loadApps()
    if (tab === 'logs' && logsState === 'loading') void loadLogs()
  }, [tab, promptsState, basesState, appsState, logsState, loadPrompts, loadBases, loadApps, loadLogs])

  const currentPrompt = useMemo(() => prompts.find((p) => p.id === promptId) ?? null, [prompts, promptId])

  const selectPrompt = (p: PromptTemplate) => {
    setPromptId(p.id)
    setPromptDraft(p.content)
    setPromptName(p.name)
    setPromptNotice('')
  }

  const savePromptVersion = async () => {
    if (!currentPrompt) return
    if (!promptDraft.trim()) {
      setPromptNotice('模板正文不能为空')
      return
    }
    setPromptBusy(true)
    setPromptNotice('')
    try {
      const saved = await aiApi.savePrompt({
        key: currentPrompt.key,
        name: promptName || currentPrompt.name,
        scene: currentPrompt.scene,
        content: promptDraft,
        version: `v${(currentPrompt.version ?? 1) + 1}`,
      })
      setPrompts((prev) => {
        const exists = prev.some((p) => p.id === saved.id)
        return exists ? prev.map((p) => (p.id === saved.id ? saved : p)) : [saved, ...prev]
      })
      setPromptId(saved.id)
      setPromptDraft(saved.content)
      setPromptNotice(`已保存为 ${saved.version ?? '新版本'}。`)
    } catch (e) {
      setPromptNotice(e instanceof Error ? e.message : '保存失败')
    } finally {
      setPromptBusy(false)
    }
  }

  const setDefault = async (m: ModelConfig) => {
    setDefaultBusy(m.id)
    try {
      await aiApi.saveModel({ ...m, is_default: true })
      setModels((prev) => prev.map((x) => ({ ...x, is_default: x.id === m.id })))
    } catch (e) {
      setModelsError(e instanceof Error ? e.message : '切换默认模型失败')
    } finally {
      setDefaultBusy(null)
    }
  }

  const saveChunk = () => {
    // 契约中暂无知识库切片参数更新接口，此处仅本地确认，缺字段已上报
    setChunkNotice('切片参数已记录（等待后端开放知识库参数更新接口）。')
  }

  const currentKb = bases.find((b) => b.id === kbId) ?? null

  const dayData = useMemo(
    () => (stats?.by_day ?? []).map((d) => ({ date: d.date, count: d.count })),
    [stats],
  )

  return (
    <>
      <PageHeader
        title="AI 中台"
        sub="模型接入、Prompt 版本、知识库运维、应用发布与全链路调用日志"
        actions={
          <button
            className="btn"
            onClick={() => {
              if (tab === 'models') void loadModels()
              if (tab === 'prompts') void loadPrompts()
              if (tab === 'knowledge') void loadBases()
              if (tab === 'apps') void loadApps()
              if (tab === 'logs') void loadLogs()
            }}
          >
            刷新
          </button>
        }
      />

      <div className="tabs" role="tablist" aria-label="中台视图" style={{ marginBottom: 20 }}>
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={`tabs__item${tab === t.key ? ' tabs__item--active' : ''}`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ---------------- 模型接入 ---------------- */}
      {tab === 'models' ? (
        <Panel title="模型接入" desc="多模型分级调用，默认模型用于通用对话与生成" flush>
          <div style={{ padding: '8px 16px 16px' }}>
            {modelsState === 'loading' ? <Loading rows={4} /> : null}
            {modelsState === 'error' ? (
              <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                <span>{modelsError}</span>
                <button className="btn btn--sm" onClick={() => void loadModels()}>
                  重试
                </button>
              </div>
            ) : null}
            {modelsState === 'ready' && models.length === 0 ? <Empty>尚未接入模型，先添加一个模型配置。</Empty> : null}
            {modelsState === 'ready' && models.length > 0 ? (
              <table className="table">
                <thead>
                  <tr>
                    <th>名称</th>
                    <th>提供方</th>
                    <th>模型</th>
                    <th>能力分级</th>
                    <th>状态</th>
                    <th style={{ textAlign: 'right' }}>默认</th>
                  </tr>
                </thead>
                <tbody>
                  {models.map((m) => (
                    <tr key={m.id}>
                      <td>
                        <div className="table__primary">{m.name}</div>
                        {m.endpoint ? <div className="table__sub mono">{m.endpoint}</div> : null}
                      </td>
                      <td>{m.provider}</td>
                      <td className="mono small">{m.model}</td>
                      <td>{TIER_ZH[m.tier] ?? m.tier ?? '–'}</td>
                      <td>
                        <Pill tone={statusTone(m.status)}>{m.status === 'enabled' ? '可用' : m.status}</Pill>
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        {m.is_default ? (
                          <Pill tone="positive">默认</Pill>
                        ) : (
                          <button
                            className="link-btn"
                            onClick={() => void setDefault(m)}
                            disabled={defaultBusy === m.id}
                          >
                            {defaultBusy === m.id ? '切换中…' : '设为默认'}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
          </div>
        </Panel>
      ) : null}

      {/* ---------------- Prompt 模板 ---------------- */}
      {tab === 'prompts' ? (
        <div className="grid" style={{ gridTemplateColumns: '260px minmax(0, 1fr)', gap: 20, alignItems: 'start' }}>
          <Panel title="模板列表" desc={`共 ${prompts.length} 个`} flush>
            <div style={{ maxHeight: 'calc(100vh - 320px)', overflowY: 'auto', padding: '4px 0' }}>
              {promptsState === 'loading' ? (
                <div style={{ padding: '0 16px' }}>
                  <Loading rows={4} />
                </div>
              ) : null}
              {promptsState === 'error' ? (
                <div style={{ padding: '0 16px' }}>
                  <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                    <span>{promptsError}</span>
                    <button className="btn btn--sm" onClick={() => void loadPrompts()}>
                      重试
                    </button>
                  </div>
                </div>
              ) : null}
              {promptsState === 'ready' && prompts.length === 0 ? (
                <div style={{ padding: '0 16px' }}>
                  <Empty>还没有 Prompt 模板</Empty>
                </div>
              ) : null}
              {promptsState === 'ready' ? (
                <ul>
                  {prompts.map((p) => {
                    const on = p.id === promptId
                    return (
                      <li key={p.id}>
                        <button
                          onClick={() => selectPrompt(p)}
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
                          <div className="small" style={{ fontWeight: on ? 500 : 400 }}>
                            {p.name}
                          </div>
                          <div className="small muted mono" style={{ fontSize: 10.5 }}>
                            {p.key} · {p.version}
                          </div>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              ) : null}
            </div>
          </Panel>

          <Panel
            title={currentPrompt ? currentPrompt.name : 'Prompt 编辑器'}
            desc={
              currentPrompt
                ? `场景 ${currentPrompt.scene} · 版本 ${currentPrompt.version} · 更新于 ${fmtTime(currentPrompt.updated_at)}`
                : '选择左侧模板后编辑'
            }
            action={
              currentPrompt ? (
                <div className="row" style={{ gap: 8 }}>
                  <span className="small muted mono">版本 {currentPrompt.version}</span>
                  <button className="btn btn--sm btn--primary" onClick={() => void savePromptVersion()} disabled={promptBusy}>
                    {promptBusy ? '保存中…' : '保存为新版本'}
                  </button>
                </div>
              ) : null
            }
          >
            {!currentPrompt ? (
              <Empty>选择左侧一个模板开始编辑</Empty>
            ) : (
              <div className="stack" style={{ gap: 14 }}>
                {promptNotice ? (
                  <div className="small" style={{ color: promptNotice.includes('失败') || promptNotice.includes('不能为空') ? 'var(--negative)' : 'var(--positive)' }}>
                    {promptNotice}
                  </div>
                ) : null}
                <label className="field">
                  <span className="field__label">模板名称</span>
                  <input className="input" value={promptName} onChange={(e) => setPromptName(e.target.value)} />
                </label>
                <label className="field">
                  <span className="field__label">模板正文（支持 &#123;变量&#125; 占位）</span>
                  <textarea
                    className="textarea mono"
                    style={{ minHeight: 340, fontSize: 12, lineHeight: 1.75 }}
                    value={promptDraft}
                    onChange={(e) => setPromptDraft(e.target.value)}
                    spellCheck={false}
                  />
                </label>
                <div className="small muted" style={{ lineHeight: 1.7 }}>
                  保存后生成新版本，旧版本保留可回滚；变量占位在运行时会由 Agent 注入。
                </div>
              </div>
            )}
          </Panel>
        </div>
      ) : null}

      {/* ---------------- 知识库运维 ---------------- */}
      {tab === 'knowledge' ? (
        <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) 380px', gap: 20, alignItems: 'start' }}>
          <Panel title="知识库列表" desc="文档数、切片数与检索模式" flush>
            <div style={{ padding: '8px 16px 16px' }}>
              {basesState === 'loading' ? <Loading rows={4} /> : null}
              {basesState === 'error' ? (
                <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                  <span>{basesError}</span>
                  <button className="btn btn--sm" onClick={() => void loadBases()}>
                    重试
                  </button>
                </div>
              ) : null}
              {basesState === 'ready' && bases.length === 0 ? <Empty>还没有知识库</Empty> : null}
              {basesState === 'ready' && bases.length > 0 ? (
                <table className="table">
                  <thead>
                    <tr>
                      <th>知识库</th>
                      <th className="num">文档数</th>
                      <th className="num">切片数</th>
                      <th>更新时间</th>
                      <th style={{ textAlign: 'right' }}>运维</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bases.map((b) => (
                      <tr key={b.id} style={{ background: b.id === kbId ? 'var(--active)' : undefined }}>
                        <td>
                          <div className="table__primary">{b.name}</div>
                          <div className="table__sub mono">{b.code}</div>
                        </td>
                        <td className="num">{b.doc_count}</td>
                        <td className="num">{b.chunk_count}</td>
                        <td className="small num">{fmtTime(b.updated_at)}</td>
                        <td style={{ textAlign: 'right' }}>
                          <button className="link-btn" onClick={() => setKbId(b.id)}>
                            {b.id === kbId ? '已选中' : '配置切片'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}
            </div>
          </Panel>

          <Panel title="切片参数" desc={currentKb ? `当前：${currentKb.name}` : '选择知识库后配置'}>
            {!currentKb ? (
              <Empty>先在左侧选择一个知识库</Empty>
            ) : (
              <div className="stack" style={{ gap: 16 }}>
                <label className="field">
                  <span className="field__label">切片长度 chunk_size</span>
                  <input
                    className="input num"
                    value={chunkForm.chunk_size}
                    onChange={(e) => setChunkForm((f) => ({ ...f, chunk_size: e.target.value }))}
                  />
                  <span className="field__hint">字符数，制度类文档建议 300-500</span>
                </label>
                <label className="field">
                  <span className="field__label">重叠长度 chunk_overlap</span>
                  <input
                    className="input num"
                    value={chunkForm.chunk_overlap}
                    onChange={(e) => setChunkForm((f) => ({ ...f, chunk_overlap: e.target.value }))}
                  />
                  <span className="field__hint">避免条文被切断，建议为切片长度的 15%-20%</span>
                </label>
                <label className="field">
                  <span className="field__label">召回条数 top_k</span>
                  <input
                    className="input num"
                    value={chunkForm.top_k}
                    onChange={(e) => setChunkForm((f) => ({ ...f, top_k: e.target.value }))}
                  />
                  <span className="field__hint">送入大模型的切片数量，越大越全但更慢</span>
                </label>
                {chunkNotice ? (
                  <div className="small" style={{ color: 'var(--positive)' }}>
                    {chunkNotice}
                  </div>
                ) : null}
                <button className="btn btn--primary" onClick={saveChunk}>
                  保存参数
                </button>
              </div>
            )}
          </Panel>
        </div>
      ) : null}

      {/* ---------------- 应用发布 ---------------- */}
      {tab === 'apps' ? (
        <>
          {appsState === 'loading' ? (
            <Panel title="应用清单">
              <Loading rows={4} />
            </Panel>
          ) : null}
          {appsState === 'error' ? (
            <Panel title="应用清单">
              <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                <span>{appsError}</span>
                <button className="btn btn--sm" onClick={() => void loadApps()}>
                  重试
                </button>
              </div>
            </Panel>
          ) : null}
          {appsState === 'ready' && apps.length === 0 ? (
            <Panel title="应用清单">
              <Empty>还没有发布应用</Empty>
            </Panel>
          ) : null}
          {appsState === 'ready' && apps.length > 0 ? (
            <div className="grid grid--3">
              {apps.map((a, i) => (
                <article key={a.id ?? `${a.code}-${i}`} className="panel" style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div className="row" style={{ justifyContent: 'space-between', gap: 8, alignItems: 'flex-start' }}>
                    <div>
                      <h3 style={{ fontSize: 14, fontWeight: 500 }}>{a.name ?? '未命名应用'}</h3>
                      {a.code ? <div className="small muted mono" style={{ fontSize: 10.5 }}>{a.code}</div> : null}
                    </div>
                    <Pill tone={statusTone(a.status ?? '')}>
                      {a.is_published === false ? '未发布' : a.status === 'enabled' ? '已发布' : a.status || '–'}
                    </Pill>
                  </div>
                  <div className="row small muted" style={{ gap: 10 }}>
                    <span>{APP_TYPE_ZH[a.app_type ?? ''] ?? a.app_type ?? '–'}</span>
                    {a.mode ? <span className="mono">{a.mode}</span> : null}
                  </div>
                  <p className="small muted" style={{ lineHeight: 1.6, flex: 1 }}>
                    {a.description || '暂无应用说明'}
                  </p>
                  <div className="row small" style={{ justifyContent: 'space-between' }}>
                    <span className="muted">累计调用</span>
                    <span className="num">{a.call_count ?? 0}</span>
                  </div>
                </article>
              ))}
            </div>
          ) : null}
        </>
      ) : null}

      {/* ---------------- 调用日志 ---------------- */}
      {tab === 'logs' ? (
        <div className="stack">
          {logsState === 'loading' ? (
            <Panel title="调用统计">
              <Loading rows={3} />
            </Panel>
          ) : null}
          {logsState === 'error' ? (
            <Panel title="调用日志">
              <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                <span>{logsError}</span>
                <button className="btn btn--sm" onClick={() => void loadLogs()}>
                  重试
                </button>
              </div>
            </Panel>
          ) : null}
          {logsState === 'ready' && stats ? (
            <>
              <div className="kpi-strip">
                <div className="kpi-cell">
                  <div className="kpi-cell__label">总调用</div>
                  <div className="kpi-cell__value">{stats.total_calls}</div>
                </div>
                <div className="kpi-cell">
                  <div className="kpi-cell__label">成功率</div>
                  <div className="kpi-cell__value">
                    {Math.round((stats.success_rate ?? 0) * (stats.success_rate <= 1 ? 100 : 1))}
                    <span className="kpi-cell__unit">%</span>
                  </div>
                </div>
                <div className="kpi-cell">
                  <div className="kpi-cell__label">平均耗时</div>
                  <div className="kpi-cell__value">
                    {Math.round(stats.avg_latency_ms ?? 0)}
                    <span className="kpi-cell__unit">ms</span>
                  </div>
                </div>
                <div className="kpi-cell">
                  <div className="kpi-cell__label">Tokens</div>
                  <div className="kpi-cell__value">{stats.tokens}</div>
                </div>
              </div>

              <Panel title="按天调用量" desc="近两周中台调用次数">
                <Chart
                  spec={{ type: 'line', x: 'date', y: 'count', unit: '次' }}
                  data={dayData}
                  height={230}
                  emptyText="暂无调用趋势数据"
                />
              </Panel>
            </>
          ) : null}

          {logsState === 'ready' ? (
            <Panel title="调用日志" desc={`最近 ${logs.length} 条记录`} flush>
              <div style={{ padding: '8px 16px 16px' }}>
                {logs.length === 0 ? (
                  <Empty>暂无调用日志</Empty>
                ) : (
                  <table className="table table--compact">
                    <thead>
                      <tr>
                        <th>场景</th>
                        <th>模型</th>
                        <th>状态</th>
                        <th className="num">耗时</th>
                        <th className="num">Tokens</th>
                        <th className="num">时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {logs.map((l) => (
                        <tr key={l.id}>
                          <td>{l.scene || '–'}</td>
                          <td className="mono small">{l.model || '–'}</td>
                          <td>
                            <Pill tone={statusTone(l.status)}>{l.status === 'success' ? '成功' : l.status}</Pill>
                          </td>
                          <td className="num">{l.latency_ms ?? '–'}</td>
                          <td className="num">{l.tokens ?? '–'}</td>
                          <td className="num small">{fmtTime(l.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </Panel>
          ) : null}
        </div>
      ) : null}
    </>
  )
}
