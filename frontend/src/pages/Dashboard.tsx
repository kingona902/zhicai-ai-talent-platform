import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import type { EChartsOption } from 'echarts'
import Chart, { multiLineOption } from '../components/Chart'
import { KpiStrip, Loading, PageHeader, Panel, Empty, Pill, statusTone } from '../components/ui'
import { IconArrowRight, IconRefresh } from '../components/icons'
import { analyticsApi } from '../api/service'
import { aiApi } from '../api/modules'
import { ApiError } from '../api/client'
import type { AgentRun, OverviewData } from '../types'
import './Dashboard.css'

/** 从设计令牌读取图表色，避免在页面里硬编码颜色 */
function token(name: string): string | undefined {
  if (typeof window === 'undefined') return undefined
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || undefined
}

/** 后端 alerts.level → 展示色点与动作文案（契约只给了 level/title/detail） */
const ALERT_META: Record<string, { tone: 'negative' | 'warning' | 'info'; dot: string; action: string }> = {
  high: { tone: 'negative', dot: 'var(--negative)', action: '立即处理' },
  critical: { tone: 'negative', dot: 'var(--negative)', action: '立即处理' },
  warning: { tone: 'warning', dot: 'var(--warning)', action: '查看详情' },
  medium: { tone: 'warning', dot: 'var(--warning)', action: '查看详情' },
  low: { tone: 'info', dot: 'var(--accent)', action: '了解' },
  info: { tone: 'info', dot: 'var(--accent)', action: '了解' },
}

function alertMeta(level: string) {
  return ALERT_META[level?.toLowerCase()] ?? { tone: 'info' as const, dot: 'var(--accent)', action: '查看详情' }
}

/** 预警标题 → 该去哪个功能页处理（契约未给 action 字段，先按关键词兜底） */
function alertRoute(title: string): string {
  if (/测评|试卷|作答/.test(title)) return '/assessments'
  if (/培训|课程|学习/.test(title)) return '/training'
  if (/匹配|岗位|梯队|断层|空缺/.test(title)) return '/matches'
  if (/知识|制度|文档/.test(title)) return '/knowledge'
  if (/Agent|模型|Prompt|智能体/i.test(title)) return '/platform'
  return '/talents'
}

function fmtDuration(ms?: number): string {
  if (ms === undefined || ms === null || Number.isNaN(ms)) return '–'
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(1)} s`
}

function fmtDelta(v?: number): string {
  if (v === undefined || v === null || Number.isNaN(v)) return '较上月持平'
  const sign = v > 0 ? '+' : ''
  return `较上月 ${sign}${v.toFixed(1)}`
}

export default function Dashboard() {
  const nav = useNavigate()
  const [overview, setOverview] = useState<OverviewData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [runs, setRuns] = useState<AgentRun[]>([])
  const [runsLoading, setRunsLoading] = useState(true)
  const [runsError, setRunsError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await analyticsApi.overview()
      setOverview(data)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '总览数据加载失败，请稍后重试。')
    } finally {
      setLoading(false)
    }
  }, [])

  const loadRuns = useCallback(async () => {
    setRunsLoading(true)
    setRunsError('')
    try {
      const res = await aiApi.runs({ page: 1, page_size: 5 })
      setRuns(res.items ?? [])
    } catch (e) {
      setRunsError(e instanceof ApiError ? e.message : 'AI 运行记录加载失败。')
    } finally {
      setRunsLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
    void loadRuns()
  }, [load, loadRuns])

  const trendOption = useMemo<EChartsOption | undefined>(() => {
    if (!overview || overview.trend.length === 0) return undefined
    return multiLineOption(
      overview.trend.map((t) => t.period),
      [
        { name: '测评均分', data: overview.trend.map((t) => t.assessment), color: token('--chart-1') },
        { name: '培训完成度', data: overview.trend.map((t) => t.training), color: token('--chart-2') },
        { name: '人才流动指数', data: overview.trend.map((t) => t.flow), color: token('--chart-3') },
      ],
      '',
    )
  }, [overview])

  /** 横向条形：部门人才结构 */
  const deptOption = useMemo<EChartsOption | undefined>(() => {
    if (!overview || overview.talent_by_dept.length === 0) return undefined
    const sorted = [...overview.talent_by_dept].sort((a, b) => a.value - b.value)
    return {
      animationDuration: 420,
      grid: { left: 8, right: 28, top: 8, bottom: 4, containLabel: true },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: token('--surface'),
        borderColor: token('--border'),
        borderWidth: 1,
        textStyle: { color: token('--text'), fontSize: 12 },
      },
      xAxis: {
        type: 'value',
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: token('--rule') } },
        axisLabel: { color: token('--muted'), fontSize: 11.5 },
        splitNumber: 4,
      },
      yAxis: {
        type: 'category',
        data: sorted.map((d) => d.name),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: token('--muted'), fontSize: 11.5 },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 14,
          itemStyle: { color: token('--chart-1'), borderRadius: [0, 3, 3, 0] },
          label: {
            show: true,
            position: 'right',
            color: token('--muted'),
            fontSize: 11.5,
            formatter: '{c} 人',
          },
          data: sorted.map((d) => d.value),
        },
      ],
    }
  }, [overview])

  /** 能力雷达：总览只有全员均分，不叠基准线（Chart 默认 radar 会补基准系列） */
  const radarOption = useMemo<EChartsOption | undefined>(() => {
    if (!overview || overview.radar.length === 0) return undefined
    return {
      animationDuration: 420,
      tooltip: {
        trigger: 'item',
        backgroundColor: token('--surface'),
        borderColor: token('--border'),
        borderWidth: 1,
        textStyle: { color: token('--text'), fontSize: 12 },
      },
      radar: {
        indicator: overview.radar.map((d) => ({ name: d.name, max: 100 })),
        radius: '64%',
        splitNumber: 4,
        axisName: { color: token('--muted'), fontSize: 11.5 },
        splitLine: { lineStyle: { color: token('--rule') } },
        splitArea: { areaStyle: { color: [token('--surface') ?? '', token('--ground') ?? ''] } },
        axisLine: { lineStyle: { color: token('--rule') } },
      },
      series: [
        {
          type: 'radar',
          symbolSize: 4,
          lineStyle: { width: 2, color: token('--chart-1') },
          itemStyle: { color: token('--chart-1') },
          areaStyle: { color: token('--pill-info-bg') },
          data: [{ value: overview.radar.map((d) => d.value), name: '全员均分' }],
        },
      ],
    }
  }, [overview])

  const kpiItems = useMemo(() => {
    if (!overview) return []
    return overview.kpis.map((k) => ({
      label: k.label,
      value: <span className="num">{Number.isFinite(k.value) ? (k.unit === '%' ? k.value.toFixed(1) : k.value) : '–'}</span>,
      unit: k.unit === '%' ? '%' : k.unit,
      delta: fmtDelta(k.delta),
      deltaDir: (k.delta ?? 0) > 0 ? ('up' as const) : (k.delta ?? 0) < 0 ? ('down' as const) : undefined,
    }))
  }, [overview])

  if (loading) {
    return (
      <>
        <PageHeader title="平台总览" sub="正在汇总人才盘子、AI 运行与待办。" />
        <div className="stack">
          <Panel title="风险与待办">
            <Loading rows={4} />
          </Panel>
          <Panel>
            <Loading rows={2} />
          </Panel>
          <div className="dashboard__main-grid">
            <Panel title="人才能力趋势">
              <Loading rows={5} />
            </Panel>
            <Panel title="人才结构">
              <Loading rows={5} />
            </Panel>
          </div>
        </div>
      </>
    )
  }

  if (error || !overview) {
    return (
      <>
        <PageHeader title="平台总览" sub="人才盘子、AI 运行与待办的一屏汇总。" />
        <div className="dashboard__error">
          <div className="dashboard__error-title">总览数据没有加载成功</div>
          <div className="dashboard__error-text">{error || '接口返回为空，请稍后重试。'}</div>
          <button className="btn btn--primary" onClick={() => void load()} type="button">
            <IconRefresh />
            重新加载
          </button>
        </div>
      </>
    )
  }

  const totalTalents = overview.kpis.find((k) => k.key === 'talent_total' || k.key === 'talents')?.value
  const alertCount = overview.alerts.length

  return (
    <>
      <PageHeader
        title="平台总览"
        sub={
          <>
            今天最需要关注的 {alertCount} 件事，以及人才盘子的整体走势
            {totalTalents !== undefined ? (
              <>
                ；当前在册 <span className="num">{totalTalents}</span> 人
              </>
            ) : null}
          </>
        }
        actions={
          <button className="btn btn--ghost btn--sm" onClick={() => void load()} type="button">
            <IconRefresh />
            刷新
          </button>
        }
      />

      <div className="stack">
        {/* 1. 风险与待办 */}
        <Panel
          title="风险与待办"
          desc={alertCount > 0 ? `共 ${alertCount} 项需要今天处理` : undefined}
          flush
          action={
            alertCount > 0 ? (
              <button className="btn btn--ghost btn--sm" onClick={() => nav('/matches')} type="button">
                全部预警
                <IconArrowRight />
              </button>
            ) : undefined
          }
        >
          {alertCount === 0 ? (
            <div className="dashboard__alerts-empty">
              <Empty>今天没有新增风险项，人才盘子运转正常。</Empty>
            </div>
          ) : (
            <ul className="alert-list">
              {overview.alerts.map((a, i) => {
                const meta = alertMeta(a.level)
                return (
                  <li className="alert-row" key={`${a.title}-${i}`}>
                    <button
                      type="button"
                      className="alert-row__main"
                      onClick={() => nav(alertRoute(a.title))}
                      aria-label={`${a.title}，${meta.action}`}
                    >
                      <span className="alert-row__dot" style={{ background: meta.dot }} aria-hidden="true" />
                      <span className="alert-row__body">
                        <span className="alert-row__title">{a.title}</span>
                        <span className="alert-row__detail">{a.detail}</span>
                      </span>
                      <span className={`alert-row__action alert-row__action--${meta.tone}`}>{meta.action}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </Panel>

        {/* 2. KPI */}
        <KpiStrip items={kpiItems} />

        {/* 3. 主图表区 */}
        <div className="dashboard__main-grid">
          <Panel title="人才能力趋势" desc="近六个月测评均分、培训完成度与流动指数">
            <Chart
              spec={{ type: 'line', x: 'period', y: 'assessment' }}
              data={overview.trend as unknown as Record<string, unknown>[]}
              option={trendOption}
              height={272}
              emptyText="暂无趋势数据，完成首次测评后可见"
            />
          </Panel>
          <Panel title="人才结构" desc="按部门人数分布">
            <Chart
              spec={{ type: 'bar', x: 'name', y: 'value' }}
              data={overview.talent_by_dept as unknown as Record<string, unknown>[]}
              option={deptOption}
              height={272}
              emptyText="暂无部门人才数据"
            />
          </Panel>
        </div>

        {/* 4. 职级分布 + 能力雷达 */}
        <div className="dashboard__sub-grid">
          <Panel title="职级分布" desc="各职级在册人数">
            <Chart
              spec={{ type: 'bar', x: 'name', y: 'value', unit: ' 人' }}
              data={overview.level_distribution as unknown as Record<string, unknown>[]}
              height={240}
              emptyText="暂无职级数据"
            />
          </Panel>
          <Panel title="能力雷达" desc="全员能力均分">
            <Chart
              spec={{ type: 'radar', x: 'name', y: 'value' }}
              data={overview.radar as unknown as Record<string, unknown>[]}
              option={radarOption}
              height={240}
              emptyText="能力维度尚未生成"
            />
          </Panel>
        </div>

        {/* 5. 最近 AI 运行 */}
        <Panel
          title="最近 AI 运行"
          desc="Agent 执行轨迹与耗时"
          flush
        >
          {runsLoading ? (
            <div className="dashboard__runs-pad">
              <Loading rows={3} />
            </div>
          ) : runsError ? (
            <div className="dashboard__runs-pad">
              <div className="dashboard__inline-error">
                {runsError}
                <button className="link-btn" onClick={() => void loadRuns()} type="button">
                  重试
                </button>
              </div>
            </div>
          ) : runs.length === 0 ? (
            <div className="dashboard__runs-pad">
              <Empty>最近没有 Agent 运行，发起一次简历解析或测评生成即可看到轨迹。</Empty>
            </div>
          ) : (
            <table className="table table--compact dashboard__runs">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>状态</th>
                  <th className="num">耗时</th>
                  <th>发生时间</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.run_id}>
                    <td>
                      <span className="table__primary">{r.agent_name || r.agent_key}</span>
                    </td>
                    <td>
                      <Pill tone={statusTone(r.status)}>{r.status}</Pill>
                    </td>
                    <td className="num">{fmtDuration(r.duration_ms)}</td>
                    <td className="table__sub">{r.created_at?.replace('T', ' ').slice(0, 16) || '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      </div>
    </>
  )
}
