import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Empty, KpiStrip, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import { assessmentApi } from '../api/service'
import type { AssessmentTask, PageResult } from '../types'

const TASK_STATUS: Record<string, string> = {
  draft: '草稿',
  assigned: '待作答',
  pending: '待作答',
  in_progress: '作答中',
  running: '作答中',
  submitted: '已提交',
  graded: '已评阅',
  reported: '已出报告',
  completed: '已完成',
  expired: '已截止',
  canceled: '已取消',
}

/** 还没交卷、还能进去做题的状态 */
const isOpen = (s: string) => ['assigned', 'pending', 'in_progress', 'running'].includes(s)
/** 已经做完、有结果可看的状态 */
const isFinished = (s: string) => ['submitted', 'graded', 'reported', 'completed'].includes(s)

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

export default function MyExams() {
  const [rows, setRows] = useState<AssessmentTask[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      // 后端 list_tasks 带 apply_scope：employee 只能捞到分到自己头上的任务，
      // manager 看本部门，hr/admin 看全量——所以这里不需要前端再过滤
      const raw = await assessmentApi.tasks({ page_size: 200 })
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

  const open = rows.filter((t) => isOpen(t.status))
  const done = rows.filter((t) => isFinished(t.status))
  const latest = done[0]

  return (
    <>
      <PageHeader title="我的考试" sub="分到你头上的测评任务，点进去就能作答" />

      <KpiStrip
        items={[
          { label: '待作答', value: open.length, unit: '场' },
          { label: '已完成', value: done.length, unit: '场' },
          {
            label: '最近得分',
            value: latest?.score != null ? Number(latest.score).toFixed(1) : '–',
            delta: latest ? latest.assessment_name : undefined,
          },
        ]}
      />

      {loading ? (
        <Panel title="任务列表">
          <Loading rows={4} />
        </Panel>
      ) : error ? (
        <Panel title="任务列表">
          <Empty>{error}</Empty>
        </Panel>
      ) : rows.length === 0 ? (
        <Panel title="任务列表">
          <Empty>当前没有分给你的测评任务。等 HR 或部门管理者下发后，这里会出现待作答的考试。</Empty>
        </Panel>
      ) : (
        <Panel title="任务列表" desc={`共 ${rows.length} 条，按提交时间倒序`}>
          <table className="table">
            <thead>
              <tr>
                <th>测评名称</th>
                <th>状态</th>
                <th>截止时间</th>
                <th>得分</th>
                <th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id}>
                  <td>
                    <div className="table__primary">{t.assessment_name || '未命名测评'}</div>
                    <div className="table__sub">{t.dept_name || '–'}</div>
                  </td>
                  <td>
                    <Pill tone={statusTone(t.status)}>{TASK_STATUS[t.status] || t.status}</Pill>
                  </td>
                  <td className="small">{fmtDate(t.deadline)}</td>
                  <td className="small">{t.score != null ? Number(t.score).toFixed(1) : '–'}</td>
                  <td style={{ textAlign: 'right' }}>
                    <Link className="btn btn--sm" to={`/assessments/${t.id}`}>
                      {isOpen(t.status) ? '开始作答' : isFinished(t.status) ? '查看报告' : '查看'}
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
