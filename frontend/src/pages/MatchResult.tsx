import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Empty, Loading, PageHeader, Panel } from '../components/ui'
import Chart from '../components/Chart'
import { matchApi } from '../api/service'
import type { MatchCandidate, MatchResult as MatchResultType } from '../types'

/** 匹配度着色：>=85 正色，60-85 强调色，<60 灰。禁止彩虹色。 */
function scoreColor(score: number): string {
  if (score >= 85) return 'var(--positive)'
  if (score >= 60) return 'var(--accent)'
  return 'var(--muted)'
}

function fmtDate(iso?: string): string {
  if (!iso) return '–'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/** 分数段直方图数据 */
function histogram(candidates: MatchCandidate[]): { band: string; count: number }[] {
  const bands = ['<60', '60-69', '70-79', '80-84', '85-89', '90-100']
  const counts = bands.map((band) => ({ band, count: 0 }))
  for (const c of candidates) {
    const s = c.score
    if (s < 60) counts[0].count += 1
    else if (s < 70) counts[1].count += 1
    else if (s < 80) counts[2].count += 1
    else if (s < 85) counts[3].count += 1
    else if (s < 90) counts[4].count += 1
    else counts[5].count += 1
  }
  return counts
}

function DimensionBar({ label, score, weight, reason }: { label: string; score: number; weight: number; reason?: string }) {
  const pct = Math.max(0, Math.min(100, score))
  return (
    <div>
      <div style={{ display: 'grid', gridTemplateColumns: '88px minmax(0, 1fr) 40px 52px', gap: 10, alignItems: 'center' }}>
        <span className="small" title={label} style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {label}
        </span>
        <div className="track" style={{ height: 4 }}>
          <div className="track__fill" style={{ width: `${pct}%`, background: scoreColor(score) }} />
        </div>
        <span className="num small" style={{ textAlign: 'right' }}>
          {score}
        </span>
        <span className="num small muted" style={{ textAlign: 'right' }}>
          权重 {Math.round(weight * 100) / 100}
        </span>
      </div>
      {reason ? (
        <div className="small muted" style={{ marginTop: 4, lineHeight: 1.5 }}>
          {reason}
        </div>
      ) : null}
    </div>
  )
}

function CandidateRow({ c, rank }: { c: MatchCandidate; rank: number }) {
  const [open, setOpen] = useState(rank === 0)
  const pct = Math.max(0, Math.min(100, c.score))
  return (
    <>
      <tr>
        <td className="num muted" style={{ width: 32 }}>
          {String(rank + 1).padStart(2, '0')}
        </td>
        <td>
          <div className="table__primary">{c.name}</div>
          <div className="table__sub">
            {c.dept_name}
            {c.position_name ? ` · ${c.position_name}` : ''}
            {c.level ? ` · ${c.level}` : ''}
          </div>
        </td>
        <td className="num" style={{ width: 76 }}>
          <span style={{ fontSize: 20, color: scoreColor(c.score) }}>{c.score}</span>
        </td>
        <td style={{ width: 180 }}>
          <div className="track">
            <div
              className="track__fill"
              style={{ width: `${Math.round(pct)}%`, background: scoreColor(c.score) }}
            />
          </div>
        </td>
        <td style={{ width: 96, textAlign: 'right' }}>
          <button className="link-btn" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
            {open ? '收起明细' : '匹配维度明细'}
          </button>
        </td>
      </tr>
      {open ? (
        <tr>
          <td />
          <td colSpan={4} style={{ paddingBottom: 16 }}>
            <div
              className="grid"
              style={{ gridTemplateColumns: 'minmax(0, 1.15fr) minmax(0, 1fr)', gap: 20, paddingTop: 4 }}
            >
              <div className="stack" style={{ gap: 8 }}>
                <div className="muted small">匹配维度</div>
                {(c.dimensions ?? []).length === 0 ? (
                  <div className="small muted">该候选人没有维度明细</div>
                ) : (
                  <div className="stack" style={{ gap: 8 }}>
                    {c.dimensions.map((d) => (
                      <DimensionBar key={d.key || d.label} label={d.label} score={d.score} weight={d.weight} reason={d.reason} />
                    ))}
                  </div>
                )}
              </div>
              <div className="grid grid--2" style={{ gap: 16 }}>
                <div>
                  <div className="muted small" style={{ marginBottom: 6 }}>
                    优势亮点
                  </div>
                  {(c.reasons ?? []).length === 0 ? (
                    <div className="small muted">–</div>
                  ) : (
                    <ul className="stack" style={{ gap: 5 }}>
                      {c.reasons.map((r, i) => (
                        <li key={i} className="small" style={{ lineHeight: 1.55 }}>
                          · {r}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <div className="muted small" style={{ marginBottom: 6 }}>
                    存在短板
                  </div>
                  {(c.gaps ?? []).length === 0 ? (
                    <div className="small muted">无明显短板</div>
                  ) : (
                    <ul className="stack" style={{ gap: 5 }}>
                      {c.gaps.map((r, i) => (
                        <li key={i} className="small muted" style={{ lineHeight: 1.55 }}>
                          · {r}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </div>
          </td>
        </tr>
      ) : null}
    </>
  )
}

export default function MatchResult() {
  const { taskId = '' } = useParams()
  const [result, setResult] = useState<MatchResultType | null>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [sortDesc, setSortDesc] = useState(true)

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const res = await matchApi.task(taskId)
      setResult(res)
      setState('ready')
    } catch (e) {
      setError(e instanceof Error ? e.message : '匹配结果加载失败')
      setState('error')
    }
  }, [taskId])

  useEffect(() => {
    void load()
  }, [load])

  const candidates = useMemo(() => {
    const list = [...(result?.candidates ?? [])]
    list.sort((a, b) => (sortDesc ? b.score - a.score : a.score - b.score))
    return list
  }, [result, sortDesc])

  const hist = useMemo(() => histogram(candidates), [candidates])

  const stats = useMemo(() => {
    if (candidates.length === 0) return null
    const avg = candidates.reduce((s, c) => s + c.score, 0) / candidates.length
    const high = candidates.filter((c) => c.score >= 85).length
    return { avg: Math.round(avg * 10) / 10, high, total: candidates.length }
  }, [candidates])

  if (state === 'loading') {
    return (
      <>
        <PageHeader title="匹配结果" sub="正在计算候选人与岗位的匹配度…" />
        <Panel title="候选人">
          <Loading rows={6} />
        </Panel>
      </>
    )
  }

  if (state === 'error') {
    return (
      <>
        <PageHeader
          title="匹配结果"
          sub="匹配度按能力、经验、潜力加权计算"
          actions={
            <button className="btn" onClick={() => void load()}>
              重试
            </button>
          }
        />
        <Panel title="加载失败">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, alignItems: 'center', padding: '12px 0' }}>
            <span style={{ color: 'var(--negative)' }}>{error || '匹配结果加载失败'}</span>
            <Link className="btn btn--sm" to="/matches">
              返回岗位匹配
            </Link>
          </div>
        </Panel>
      </>
    )
  }

  const job = result?.job

  return (
    <>
      <PageHeader
        title={job ? `${job.title} · 匹配结果` : '匹配结果'}
        sub={
          <span>
            {job ? `${job.dept_name} · ${job.level} · 招聘 ${job.headcount} 人` : ''}
            {job ? ' · ' : ''}
            匹配于 {fmtDate(result?.created_at)} ·{' '}
            <Link to="/matches" style={{ textDecoration: 'underline' }}>
              返回岗位匹配
            </Link>
          </span>
        }
        actions={
          <button className="btn" onClick={() => void load()}>
            重新计算
          </button>
        }
      />

      {result?.summary ? (
        <div
          className="panel panel--raised"
          style={{ padding: '14px 16px', marginBottom: 24, fontSize: 13.5, lineHeight: 1.7 }}
        >
          <span className="muted small" style={{ marginRight: 8 }}>
            匹配摘要
          </span>
          {result.summary}
        </div>
      ) : null}

      <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) 320px', gap: 24, alignItems: 'start' }}>
        <Panel
          title="候选人才"
          desc={
            stats
              ? `${stats.total} 位候选 · 平均匹配度 ${stats.avg} · 85 分以上 ${stats.high} 位`
              : '按匹配度降序'
          }
          action={
            <button className="link-btn" onClick={() => setSortDesc((v) => !v)}>
              {sortDesc ? '匹配度降序' : '匹配度升序'}
            </button>
          }
          flush
        >
          <div style={{ padding: '8px 16px 16px' }}>
            {candidates.length === 0 ? (
              <Empty>本次匹配没有召回到候选人，可放宽硬性条件后重新匹配。</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th style={{ width: 32 }}>#</th>
                    <th>人才</th>
                    <th className="num">匹配度</th>
                    <th>分布</th>
                    <th style={{ textAlign: 'right' }}>明细</th>
                  </tr>
                </thead>
                <tbody>
                  {candidates.map((c, i) => (
                    <CandidateRow key={`${c.talent_id}-${i}`} c={c} rank={i} />
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Panel>

        <div className="stack">
          <Panel title="候选人分布" desc="按匹配度分段的候选人数">
            <Chart
              spec={{ type: 'bar', x: 'band', y: 'count', unit: '人' }}
              data={hist}
              height={220}
              emptyText="暂无候选人可分布"
            />
          </Panel>

          <Panel title="评分口径">
            <ul className="stack" style={{ gap: 8 }}>
              <li className="row small" style={{ gap: 8 }}>
                <span className="dot" style={{ background: 'var(--positive)' }} />
                匹配度 ≥ 85，能力与经验同时满足岗位要求
              </li>
              <li className="row small" style={{ gap: 8 }}>
                <span className="dot" style={{ background: 'var(--accent)' }} />
                匹配度 60 - 85，核心能力达标，部分维度待培养
              </li>
              <li className="row small" style={{ gap: 8 }}>
                <span className="dot" style={{ background: 'var(--muted)' }} />
                匹配度 &lt; 60，建议作为储备或转入培训
              </li>
            </ul>
            <div className="small muted" style={{ marginTop: 12, lineHeight: 1.7 }}>
              匹配度 = Σ（维度得分 × 维度权重），维度包含专业技能、项目经验、职级匹配、潜力、稳定性等。
              {result?.job?.match_rules?.dimension_weights ? (
                <>
                  <br />
                  本岗位权重来源：
                  {result.job.match_rules.weight_source === 'doc'
                    ? '岗位文档指定'
                    : result.job.match_rules.weight_source === 'manual'
                      ? '人工设定'
                      : '岗位族默认档'}
                  （在岗位匹配页「调整规则」可改）
                </>
              ) : null}
            </div>
          </Panel>

          <Panel title="下一步">
            <div className="stack" style={{ gap: 8 }}>
              <Link className="btn btn--sm" to={`/training?talent=${candidates[0]?.talent_id ?? ''}`} style={{ justifyContent: 'center' }}>
                为头名候选生成学习计划
              </Link>
              <Link className="btn btn--sm" to="/assessments" style={{ justifyContent: 'center' }}>
                为候选人下发测评
              </Link>
            </div>
          </Panel>
        </div>
      </div>
    </>
  )
}
