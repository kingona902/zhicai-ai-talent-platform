import { useCallback, useEffect, useMemo, useState } from 'react'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import { opsApi } from '../api/modules'
import type { AuditLog, OpsLog } from '../types'

interface HealthItem {
  key: string
  label: string
  value: string
  ok: boolean
  hint: string
}

const TOKEN = {
  ok: 'var(--positive)',
  bad: 'var(--negative)',
  idle: 'var(--muted)',
}

function toArray<T>(raw: unknown): T[] {
  if (Array.isArray(raw)) return raw as T[]
  const obj = raw as { items?: unknown } | null
  if (obj && Array.isArray(obj.items)) return obj.items as T[]
  return []
}

function fmtTime(iso?: string): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function fmtUptime(sec?: number): string {
  if (typeof sec !== 'number' || Number.isNaN(sec) || sec <= 0) return '–'
  const d = Math.floor(sec / 86400)
  const h = Math.floor((sec % 86400) / 3600)
  const m = Math.floor((sec % 3600) / 60)
  if (d > 0) return `${d} 天 ${h} 小时`
  if (h > 0) return `${h} 小时 ${m} 分`
  return `${m} 分钟`
}

/** 健康状态归一化：后端可能返回 "ok"/"healthy"/true/对象；"memory"=进程内缓存模式（可用） */
function healthValue(raw: unknown): { ok: boolean; text: string } {
  if (raw === undefined || raw === null) return { ok: false, text: '未上报' }
  if (typeof raw === 'boolean') return { ok: raw, text: raw ? '正常' : '异常' }
  if (typeof raw === 'string') {
    const s = raw.toLowerCase()
    const ok = ['ok', 'healthy', 'up', 'connected', 'ready', 'normal', 'true', 'memory'].includes(s)
    const map: Record<string, string> = {
      ok: '正常',
      healthy: '正常',
      up: '正常',
      connected: '已连接',
      ready: '就绪',
      normal: '正常',
      memory: '正常 · 内存模式',
      degraded: '降级',
      down: '不可用',
      error: '异常',
      failed: '异常',
      disconnected: '未连接',
    }
    return { ok, text: map[s] ?? raw }
  }
  if (typeof raw === 'object') {
    const o = raw as Record<string, unknown>
    const status = o.status ?? o.state ?? o.ok
    const inner = healthValue(status)
    const latency = o.latency_ms ?? o.latency
    return {
      ok: inner.ok,
      text: typeof latency === 'number' ? `${inner.text} · ${latency} ms` : inner.text,
    }
  }
  return { ok: false, text: String(raw) }
}

const LOG_STATUS_ZH: Record<string, string> = {
  success: '成功',
  failed: '失败',
  error: '失败',
  denied: '拒绝',
  running: '执行中',
}

const LEVEL_TONE = (level: string): 'positive' | 'warning' | 'negative' | 'info' | undefined => {
  const s = level.toLowerCase()
  if (['info', 'low', '普通'].includes(s)) return 'info'
  if (['warning', 'warn', '中'].includes(s)) return 'warning'
  if (['error', 'high', 'critical', '严重'].includes(s)) return 'negative'
  return undefined
}

/** 审计动作中文名 */
const AUDIT_ACTION_ZH: Record<string, string> = {
  create: '新建',
  update: '更新',
  delete: '删除',
  export: '导出',
  login: '登录',
  logout: '登出',
  grant: '授权',
  revoke: '收权',
}

/** 风险等级中文名 */
const RISK_ZH: Record<string, string> = {
  low: '低',
  medium: '中',
  high: '高',
}

/** 变更摘要：把 diff_json 的字段名列表拼成一行（超过 4 个折叠） */
function diffSummary(diff?: Record<string, unknown> | null): string {
  if (!diff) return ''
  const keys = Object.keys(diff)
  if (keys.length === 0) return ''
  const head = keys.slice(0, 4).join('、')
  return keys.length > 4 ? `${head} 等 ${keys.length} 项` : head
}

export default function Ops() {
  const [system, setSystem] = useState<Record<string, unknown> | null>(null)
  const [logs, setLogs] = useState<OpsLog[]>([])
  const [audits, setAudits] = useState<AuditLog[]>([])
  const [sysState, setSysState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [logState, setLogState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [auditState, setAuditState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [sysError, setSysError] = useState('')
  const [logError, setLogError] = useState('')
  const [auditError, setAuditError] = useState('')
  const [logFilter, setLogFilter] = useState<'all' | 'success' | 'failed'>('all')

  const loadSystem = useCallback(async () => {
    setSysState('loading')
    setSysError('')
    try {
      setSystem(await opsApi.system())
      setSysState('ready')
    } catch (e) {
      setSysError(e instanceof Error ? e.message : '系统健康检查失败')
      setSysState('error')
    }
  }, [])

  const loadLogs = useCallback(async () => {
    setLogState('loading')
    setLogError('')
    try {
      setLogs(toArray<OpsLog>(await opsApi.logs({ page_size: 50 })))
      setLogState('ready')
    } catch (e) {
      setLogError(e instanceof Error ? e.message : '操作日志加载失败')
      setLogState('error')
    }
  }, [])

  const loadAudits = useCallback(async () => {
    setAuditState('loading')
    setAuditError('')
    try {
      setAudits(toArray<AuditLog>(await opsApi.audits({ page_size: 50 })))
      setAuditState('ready')
    } catch (e) {
      setAuditError(e instanceof Error ? e.message : '审计日志加载失败')
      setAuditState('error')
    }
  }, [])

  const refreshAll = () => {
    void loadSystem()
    void loadLogs()
    void loadAudits()
  }

  useEffect(() => {
    refreshAll()
  }, [loadSystem, loadLogs, loadAudits])

  const health = useMemo<HealthItem[]>(() => {
    const keys: { key: string; label: string; hint: string }[] = [
      { key: 'db', label: '数据库', hint: 'SQLite / PostgreSQL 主库' },
      { key: 'vector', label: '向量库', hint: 'Milvus 切片检索' },
      { key: 'cache', label: '缓存', hint: '会话与热点数据' },
      { key: 'llm', label: '大模型', hint: 'LLM 接入与配额' },
    ]
    // 健康检查在后端的 checks 对象里（原来读顶层 system.db，永远取不到 → 四项全「未上报」）
    const checks = (system?.checks ?? {}) as Record<string, unknown>
    return keys.map((k) => {
      const { ok, text } = healthValue(checks[k.key])
      return { ...k, ok, value: text, hint: k.hint }
    })
  }, [system])

  const version = typeof system?.version === 'string' ? system.version : '–'
  const uptime = typeof system?.uptime_s === 'number' ? system.uptime_s : undefined

  const filteredLogs = useMemo(() => {
    if (logFilter === 'all') return logs
    return logs.filter((l) => {
      const s = (l.status ?? '').toLowerCase()
      const ok = ['success', 'ok', 'done'].includes(s)
      return logFilter === 'success' ? ok : !ok
    })
  }, [logs, logFilter])

  return (
    <>
      <PageHeader
        title="运维与日志"
        sub={
          <span>
            版本 {version} · 运行时长 {fmtUptime(uptime)}
          </span>
        }
        actions={
          <button className="btn" onClick={refreshAll}>
            刷新
          </button>
        }
      />

      {/* ---------- 系统健康 ---------- */}
      <Panel title="系统健康" desc="四类依赖的实时可用性，异常时优先看这一行" style={{ marginBottom: 24 }}>
        {sysState === 'loading' ? <Loading rows={2} /> : null}
        {sysState === 'error' ? (
          <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
            <span>{sysError}</span>
            <button className="btn btn--sm" onClick={() => void loadSystem()}>
              重试
            </button>
          </div>
        ) : null}
        {sysState === 'ready' ? (
          <>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(4, minmax(0, 1fr))',
                gap: 0,
              }}
            >
              {health.map((h, i) => (
                <div
                  key={h.key}
                  style={{
                    padding: '4px 16px 4px 0',
                    paddingLeft: i === 0 ? 0 : 16,
                    borderLeft: i === 0 ? '0' : '1px solid var(--rule)',
                    minWidth: 0,
                  }}
                >
                  <div className="row" style={{ gap: 8 }}>
                    <span
                      className="dot"
                      style={{ background: h.ok ? TOKEN.ok : (system?.checks as Record<string, unknown> | undefined)?.[h.key] === undefined ? TOKEN.idle : TOKEN.bad }}
                      aria-hidden="true"
                    />
                    <span style={{ fontSize: 13.5, fontWeight: 500 }}>{h.label}</span>
                  </div>
                  <div style={{ marginTop: 6, fontSize: 13, color: h.ok ? 'var(--text)' : 'var(--negative)' }}>
                    {h.value}
                  </div>
                  <div className="small muted" style={{ marginTop: 2 }}>
                    {h.hint}
                  </div>
                </div>
              ))}
            </div>
            <div className="row small muted" style={{ marginTop: 16, paddingTop: 12, borderTop: '1px solid var(--rule)', gap: 24 }}>
              <span>
                版本 <span className="mono">{version}</span>
              </span>
              <span>
                运行时长 <span className="num">{fmtUptime(uptime)}</span>
              </span>
            </div>
          </>
        ) : null}
      </Panel>

      {/* 操作日志与审计日志同宽并列：通知搬去顶栏后，右栏不再需要留 340px */}
      <div className="grid" style={{ gap: 24 }}>
        {/* ---------- 操作日志 ---------- */}
        <Panel
          title="操作日志"
          desc="关键操作留痕，用于审计与问题回溯"
          action={
            <div className="segmented" role="tablist" aria-label="日志筛选">
              {(
                [
                  { key: 'all', label: '全部' },
                  { key: 'success', label: '成功' },
                  { key: 'failed', label: '失败' },
                ] as const
              ).map((f) => (
                <button
                  key={f.key}
                  role="tab"
                  aria-selected={logFilter === f.key}
                  className={`segmented__item${logFilter === f.key ? ' segmented__item--active' : ''}`}
                  onClick={() => setLogFilter(f.key)}
                >
                  {f.label}
                </button>
              ))}
            </div>
          }
          flush
        >
          <div style={{ padding: '8px 16px 16px' }}>
            {logState === 'loading' ? <Loading rows={6} /> : null}
            {logState === 'error' ? (
              <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                <span>{logError}</span>
                <button className="btn btn--sm" onClick={() => void loadLogs()}>
                  重试
                </button>
              </div>
            ) : null}
            {logState === 'ready' && filteredLogs.length === 0 ? (
              <Empty>{logs.length === 0 ? '暂无操作日志' : '当前筛选下没有记录'}</Empty>
            ) : null}
            {logState === 'ready' && filteredLogs.length > 0 ? (
              <table className="table table--compact">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>用户</th>
                    <th>模块</th>
                    <th>动作</th>
                    <th>IP</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredLogs.map((l) => (
                    <tr key={l.id}>
                      <td className="num small" style={{ whiteSpace: 'nowrap' }}>
                        {fmtTime(l.created_at)}
                      </td>
                      <td>{l.user || '–'}</td>
                      <td>{l.module || '–'}</td>
                      <td>
                        <div>{l.action}</div>
                        {l.detail ? <div className="table__sub">{l.detail}</div> : null}
                      </td>
                      <td className="mono small">{l.ip || '–'}</td>
                      <td>
                        <Pill tone={statusTone(l.status)}>{LOG_STATUS_ZH[l.status] ?? l.status}</Pill>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
          </div>
        </Panel>
      </div>

      {/* ---------- 审计日志（数据变更前后快照） ---------- */}
      <Panel
        title="审计日志"
        desc="人才档案增删改的字段级留痕：谁在什么时候改了哪条数据的哪些字段"
        flush
        style={{ marginTop: 24 }}
      >
        <div style={{ padding: '8px 16px 16px' }}>
          {auditState === 'loading' ? <Loading rows={6} /> : null}
          {auditState === 'error' ? (
            <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
              <span>{auditError}</span>
              <button className="btn btn--sm" onClick={() => void loadAudits()}>
                重试
              </button>
            </div>
          ) : null}
          {auditState === 'ready' && audits.length === 0 ? <Empty>暂无记录</Empty> : null}
          {auditState === 'ready' && audits.length > 0 ? (
            <table className="table table--compact">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>操作人</th>
                  <th>动作</th>
                  <th>实体</th>
                  <th>风险等级</th>
                  <th>变更摘要</th>
                </tr>
              </thead>
              <tbody>
                {audits.map((a) => {
                  const summary = diffSummary(a.diff_json)
                  return (
                    <tr key={a.id}>
                      <td className="num small" style={{ whiteSpace: 'nowrap' }}>
                        {fmtTime(a.created_at)}
                      </td>
                      <td>{a.operator_name || '–'}</td>
                      <td>{AUDIT_ACTION_ZH[a.action] ?? a.action}</td>
                      <td>
                        <div>{a.entity_name || `#${a.entity_id ?? '–'}`}</div>
                        <div className="table__sub">
                          {a.entity_type}
                          {a.entity_id ? ` #${a.entity_id}` : ''}
                        </div>
                      </td>
                      <td>
                        <Pill tone={LEVEL_TONE(a.risk_level)}>{RISK_ZH[a.risk_level] ?? a.risk_level}</Pill>
                      </td>
                      <td className="small">
                        {summary ? (
                          <span title={Object.keys(a.diff_json ?? {}).join('、')}>{summary}</span>
                        ) : a.action === 'create' ? (
                          <span className="muted">新建（初始快照）</span>
                        ) : a.action === 'delete' ? (
                          <span className="muted">删除（留存删除前快照）</span>
                        ) : (
                          <span className="muted">–</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          ) : null}
        </div>
      </Panel>
    </>
  )
}
