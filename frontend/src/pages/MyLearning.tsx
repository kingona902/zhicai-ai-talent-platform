import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Empty, KpiStrip, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import { trainingApi } from '../api/service'
import type { LearningPlan, PageResult } from '../types'

const PLAN_STATUS: Record<string, string> = {
  not_started: '未开始',
  pending: '未开始',
  in_progress: '进行中',
  learning: '进行中',
  active: '进行中',
  running: '进行中',
  completed: '已完成',
  done: '已完成',
  failed: '未通过',
  overdue: '已逾期',
  waived: '已豁免',
}

function fmtDate(iso?: string): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getFullYear())}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

function toItems<T>(raw: PageResult<T> | T[]): T[] {
  return Array.isArray(raw) ? raw : (raw as PageResult<T>).items
}

export default function MyLearning() {
  const [rows, setRows] = useState<LearningPlan[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      // 后端 list_plans 带 apply_scope：employee 只看自己的计划
      const raw = await trainingApi.plans({ page_size: 200 })
      setRows(toItems(raw))
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const active = rows.filter((p) => ['learning', 'active', 'running'].includes(p.status))
  const done = rows.filter((p) => ['completed', 'done'].includes(p.status))
  const avgProgress = rows.length
    ? Math.round(rows.reduce((s, p) => s + (p.progress || 0), 0) / rows.length)
    : 0

  return (
    <>
      <PageHeader title="我的学习" sub="分配给你的培养计划与课程任务" />

      <KpiStrip
        items={[
          { label: '进行中', value: active.length, unit: '个' },
          { label: '已完成', value: done.length, unit: '个' },
          { label: '平均进度', value: avgProgress, unit: '%' },
        ]}
      />

      {loading ? (
        <Panel title="学习计划">
          <Loading rows={4} />
        </Panel>
      ) : error ? (
        <Panel title="学习计划">
          <Empty>{error}</Empty>
        </Panel>
      ) : rows.length === 0 ? (
        <Panel title="学习计划">
          <Empty>当前没有分配给你的学习计划。等 HR 或部门管理者生成培养方案后，这里会出现课程任务。</Empty>
        </Panel>
      ) : (
        <Panel title="学习计划" desc={`共 ${rows.length} 个计划`}>
          <table className="table">
            <thead>
              <tr>
                <th>计划名称</th>
                <th>周期</th>
                <th style={{ width: 180 }}>进度</th>
                <th>状态</th>
                <th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id}>
                  <td>
                    <div className="table__primary">{p.title}</div>
                    <div className="table__sub">
                      {p.tasks?.length ?? 0} 门课程 · {p.source === 'agent' ? 'AI 生成' : '管理员安排'}
                    </div>
                  </td>
                  <td className="small">
                    {fmtDate(p.start_date)} ~ {fmtDate(p.end_date)}
                  </td>
                  <td>
                    <div className="track">
                      <div
                        className="track__fill"
                        style={{ width: `${Math.max(0, Math.min(100, p.progress || 0))}%` }}
                      />
                    </div>
                    <div className="table__sub">{p.progress || 0}%</div>
                  </td>
                  <td>
                    <Pill tone={statusTone(p.status)}>{PLAN_STATUS[p.status] || p.status}</Pill>
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <Link className="btn btn--sm" to={`/training/plans/${p.id}`}>
                      查看课程
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
    </>
  )
}
