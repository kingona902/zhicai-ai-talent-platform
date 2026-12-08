import { useCallback, useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Empty, Loading, PageHeader, Pill, statusTone } from '../components/ui'
import { IconArrowRight, IconRefresh, IconSearch, IconUpload } from '../components/icons'
import { talentApi } from '../api/service'
import { ApiError } from '../api/client'
import type { Talent } from '../types'
import './TalentList.css'

const PAGE_SIZE = 20

/** 枚举 → 中文（契约要求前端映射） */
const LEVEL_LABEL: Record<string, string> = {
  p1: 'P1 初级',
  p2: 'P2',
  p3: 'P3 骨干',
  p4: 'P4 高级',
  p5: 'P5 专家',
  p6: 'P6 资深专家',
  p7: 'P7 领域专家',
  m1: 'M1 主管',
  m2: 'M2 经理',
  m3: 'M3 总监',
  m4: 'M4 高管',
}

const EDU_LABEL: Record<string, string> = {
  high_school: '高中及以下',
  college: '大专',
  bachelor: '本科',
  master: '硕士',
  doctor: '博士',
  other: '其他',
}

const STATUS_LABEL: Record<string, string> = {
  active: '在职',
  probation: '试用期',
  leave: '休假中',
  pending: '待入职',
  resigned: '已离职',
}

const PERF_LABEL: Record<string, string> = {
  s: 'S 卓越',
  a: 'A 优秀',
  b: 'B 良好',
  c: 'C 待改进',
  d: 'D 不达标',
}

function label(map: Record<string, string>, v?: string): string {
  if (!v) return '–'
  return map[v.toLowerCase()] ?? v
}

function perfTone(v?: string): 'positive' | 'warning' | 'negative' | 'info' | undefined {
  const s = (v || '').toLowerCase()
  if (s === 's' || s === 'a') return 'positive'
  if (s === 'b') return 'info'
  if (s === 'c') return 'warning'
  if (s === 'd') return 'negative'
  return statusTone(s)
}

function fmtScore(v?: number): string {
  if (v === undefined || v === null || Number.isNaN(v)) return '–'
  return v.toFixed(1)
}

export default function TalentList() {
  const nav = useNavigate()
  const pool = useLocation().pathname.startsWith('/talents/pool')
  const [items, setItems] = useState<Talent[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [keyword, setKeyword] = useState('')
  const [appliedKeyword, setAppliedKeyword] = useState('')
  const [dept, setDept] = useState('')
  const [education, setEducation] = useState('')
  const [level, setLevel] = useState('')
  const [status, setStatus] = useState('')

  const [semantic, setSemantic] = useState(false)
  const [nlQuery, setNlQuery] = useState('')
  const [semanticMode, setSemanticMode] = useState('')

  /** 部门下拉选项：从已加载数据里汇总，避免额外接口 */
  const [deptOptions, setDeptOptions] = useState<[string, string][]>([])

  const fetchList = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const res = pool
        ? await talentApi.pool({
            page,
            page_size: PAGE_SIZE,
            keyword: keyword.trim() || undefined,
            dept_id: dept || undefined,
            level: level || undefined,
          })
        : await talentApi.list({
            page,
            page_size: PAGE_SIZE,
            keyword: keyword.trim() || undefined,
            dept_id: dept || undefined,
            level: level || undefined,
            education: education || undefined,
            status: status || undefined,
          })
      setItems(
        (res.items ?? []).map((t) => ({
          ...t,
          id: t.id ?? (t as Talent & { talent_id?: number }).talent_id ?? t.id,
        })),
      )
      setTotal(res.total ?? 0)
      setDeptOptions((prev) => {
        const map = new Map(prev)
        for (const t of res.items ?? []) {
          if (t.dept_id !== undefined && t.dept_name) map.set(String(t.dept_id), t.dept_name)
        }
        return Array.from(map.entries()).sort((a, b) => a[1].localeCompare(b[1], 'zh-CN'))
      })
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '人才档案加载失败，请稍后重试。')
      setItems([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }, [page, keyword, dept, level, education, status, pool])

  useEffect(() => {
    if (semantic) return
    void fetchList()
  }, [fetchList, semantic])

  const runSemantic = useCallback(async () => {
    const q = nlQuery.trim()
    if (!q) {
      setError('请输入想找的人，例如「有五年以上数据分析经验、带过团队的 P5」。')
      return
    }
    setLoading(true)
    setError('')
    try {
      const res = await talentApi.semanticSearch(q, 20)
      setItems(res ?? [])
      setTotal(res?.length ?? 0)
      setSemanticMode('semantic')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '语义检索失败，请稍后重试。')
      setItems([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }, [nlQuery])

  const resetFilters = () => {
    setKeyword('')
    setDept('')
    setEducation('')
    setLevel('')
    setStatus('')
    setPage(1)
    setSemanticMode('')
  }

  const toggleSemantic = (on: boolean) => {
    setSemantic(on)
    setSemanticMode('')
    setPage(1)
  }

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const rangeFrom = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1
  const rangeTo = Math.min(page * PAGE_SIZE, total)

  const updatedAt = useMemo(() => {
    const stamps = items.map((t) => t.updated_at).filter(Boolean) as string[]
    if (stamps.length === 0) return ''
    const latest = [...stamps].sort()[stamps.length - 1]
    return latest ? latest.replace('T', ' ').slice(0, 16) : ''
  }, [items])

  const headerSub = pool
    ? `跨部门名单 ${total} 人。不含薪酬、绩效、潜力和联系方式。`
    : semantic
      ? '用自然语言描述你要找的人，返回结果按语义相关度排序。'
      : `共 ${total} 名在册人才${updatedAt ? `，最近更新 ${updatedAt}` : ''}。`

  return (
    <>
      <PageHeader
        title={pool ? '跨部门找人' : '人才档案'}
        sub={headerSub}
        actions={
          <>
            <button className="btn btn--ghost btn--sm" onClick={() => (semantic ? void runSemantic() : void fetchList())} type="button">
              <IconRefresh />
              刷新
            </button>
            <button className="btn btn--primary" onClick={() => nav('/talents/import')} type="button">
              <IconUpload />
              导入简历
            </button>
          </>
        }
      />

      {/* 筛选行 */}
      <div className="talent-filters">
        <div className="talent-filters__search">
          {semantic ? (
            <input
              className="input talent-filters__nl"
              value={nlQuery}
              onChange={(e) => setNlQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void runSemantic()
              }}
              placeholder="例如：找一位带领过 10 人团队、熟悉推荐算法的 P6"
              aria-label="语义检索输入"
            />
          ) : (
            <label className="talent-filters__input">
              <IconSearch width={14} height={14} />
              <input
                className="input"
                value={keyword}
                onChange={(e) => {
                  setKeyword(e.target.value)
                  setPage(1)
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') void fetchList()
                }}
                placeholder="搜索姓名、工号、岗位"
                aria-label="关键词搜索"
              />
            </label>
          )}

          <div className="segmented talent-filters__mode" role="group" aria-label="检索方式">
            <button
              type="button"
              className={`segmented__item${!semantic ? ' segmented__item--active' : ''}`}
              onClick={() => toggleSemantic(false)}
            >
              条件检索
            </button>
            <button
              type="button"
              className={`segmented__item${semantic ? ' segmented__item--active' : ''}`}
              onClick={() => toggleSemantic(true)}
            >
              语义检索
            </button>
          </div>
        </div>

        {!semantic ? (
          <div className="talent-filters__selects">
            <select
              className="select"
              value={dept}
              onChange={(e) => {
                setDept(e.target.value)
                setPage(1)
              }}
              aria-label="部门"
            >
              <option value="">全部部门</option>
              {deptOptions.map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
            <select
              className="select"
              value={education}
              onChange={(e) => {
                setEducation(e.target.value)
                setPage(1)
              }}
              aria-label="学历"
            >
              <option value="">全部学历</option>
              {Object.entries(EDU_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <select
              className="select"
              value={level}
              onChange={(e) => {
                setLevel(e.target.value)
                setPage(1)
              }}
              aria-label="职级"
            >
              <option value="">全部职级</option>
              {Object.entries(LEVEL_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <select
              className="select"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value)
                setPage(1)
              }}
              aria-label="在职状态"
            >
              <option value="">全部状态</option>
              {Object.entries(STATUS_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            {(keyword || dept || education || level || status) && (
              <button className="link-btn talent-filters__reset" onClick={resetFilters} type="button">
                清除条件
              </button>
            )}
          </div>
        ) : (
          <div className="talent-filters__selects">
            <button className="btn btn--primary" onClick={() => void runSemantic()} type="button" disabled={loading}>
              {loading ? '检索中…' : '开始语义检索'}
            </button>
            <span className="small muted">按语义相关度返回前 20 份档案</span>
          </div>
        )}
      </div>

      {/* 结果区 */}
      <div className="talent-results">
        {loading ? (
          <div className="talent-results__loading">
            <Loading rows={8} />
          </div>
        ) : error ? (
          <div className="talent-results__error">
            <div className="talent-results__error-title">人才档案没有加载成功</div>
            <div className="talent-results__error-text">{error}</div>
            <button
              className="btn btn--primary"
              onClick={() => (semantic ? void runSemantic() : void fetchList())}
              type="button"
            >
              <IconRefresh />
              重新加载
            </button>
          </div>
        ) : items.length === 0 ? (
          <div className="talent-results__empty">
            <Empty>
              {semanticMode
                ? '没有匹配到符合描述的档案，换一种说法，或放宽条件试试。'
                : '当前条件下没有人才档案，调整筛选条件或先导入简历。'}
            </Empty>
          </div>
        ) : (
          <>
            {/* 桌面表格 */}
            <div className="talent-table-wrap">
              <table className="table talent-table">
                <thead>
                  <tr>
                    <th>姓名 / 工号</th>
                    <th>部门</th>
                    <th>岗位</th>
                    <th>职级</th>
                    <th>学历</th>
                    <th className="num">司龄</th>
                    <th>绩效</th>
                    <th>潜力</th>
                    <th className="num">测评得分</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((t) => (
                    <tr
                      key={t.id}
                      className="talent-table__row"
                      onClick={() => {
                        if (!pool) nav(`/talents/${t.id}`)
                      }}
                    >
                      <td>
                        <div className="table__primary">{t.name}</div>
                        <div className="table__sub mono">{t.employee_no || '–'}</div>
                      </td>
                      <td>{t.dept_name || '–'}</td>
                      <td>{t.position_name || '–'}</td>
                      <td>{label(LEVEL_LABEL, t.level)}</td>
                      <td>{label(EDU_LABEL, t.education)}</td>
                      <td className="num">{t.tenure_years !== undefined ? `${t.tenure_years.toFixed(1)} 年` : '–'}</td>
                      <td>
                        <Pill tone={perfTone(t.performance)}>{label(PERF_LABEL, t.performance)}</Pill>
                      </td>
                      <td>{t.potential || '–'}</td>
                      <td className="num">{fmtScore(t.match_score)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* 移动端卡片 */}
            <ul className="talent-cards">
              {items.map((t) => (
                <li key={t.id}>
                  <button className="talent-card" onClick={() => nav(`/talents/${t.id}`)} type="button">
                    <div className="talent-card__top">
                      <span className="talent-card__name">{t.name}</span>
                      <span className="talent-card__no mono">{t.employee_no || '–'}</span>
                      <span className="talent-card__score num">{fmtScore(t.match_score)}</span>
                    </div>
                    <div className="talent-card__meta">
                      {[t.dept_name, t.position_name, label(LEVEL_LABEL, t.level), label(EDU_LABEL, t.education)]
                        .filter(Boolean)
                        .join(' · ')}
                    </div>
                    <div className="talent-card__tags">
                      <Pill tone={perfTone(t.performance)}>绩效 {label(PERF_LABEL, t.performance)}</Pill>
                      <span className="small muted">潜力 {t.potential || '–'}</span>
                      <span className="small muted num">
                        司龄 {t.tenure_years !== undefined ? t.tenure_years.toFixed(1) : '–'} 年
                      </span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      {/* 分页 */}
      {!loading && !error && items.length > 0 ? (
        <div className="talent-pager">
          <span className="talent-pager__info num">{`${rangeFrom}-${rangeTo} 共 ${total} 人`}</span>
          {semanticMode ? (
            <span className="small muted">语义检索结果不翻页</span>
          ) : (
            <div className="talent-pager__actions">
              <button className="btn btn--sm" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))} type="button">
                上一页
              </button>
              <span className="talent-pager__page num">
                {page} / {pageCount}
              </span>
              <button
                className="btn btn--sm"
                disabled={page >= pageCount}
                onClick={() => setPage((p) => Math.min(pageCount, p + 1))}
                type="button"
              >
                下一页
                <IconArrowRight />
              </button>
            </div>
          )}
        </div>
      ) : null}
    </>
  )
}
