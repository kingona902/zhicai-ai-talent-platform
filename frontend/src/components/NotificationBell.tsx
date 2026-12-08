/**
 * 顶栏通知铃铛。
 *
 * 为什么放在顶栏而不是运维页右栏：通知内容是**跨模块的个人待办**
 * （测评下发、学习到期、预警），和「运维与日志」这个主题无关；塞在
 * /ops 右栏等于让人去运维页面找自己的待办，且那栏高度写死成
 * `calc(100vh - 400px)`，不跟旁边面板对齐，永远悬空加内部小滚动条。
 *
 * 交互：点铃铛开下拉，点面板外或按 Esc 关闭；打开时刷新一次，
 * 保证切回标签页看到的是最新未读。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { opsApi } from '../api/modules'
import type { Notification } from '../types'
import { Empty, Loading, Pill } from './ui'
import { IconBell } from './icons'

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
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const LEVEL_TONE = (level: string): 'positive' | 'warning' | 'negative' | 'info' | undefined => {
  const s = level.toLowerCase()
  if (['info', 'low', '普通'].includes(s)) return 'info'
  if (['warning', 'warn', '中'].includes(s)) return 'warning'
  if (['error', 'high', 'critical', '严重'].includes(s)) return 'negative'
  return undefined
}

const LEVEL_ZH: Record<string, string> = {
  info: '通知',
  warning: '预警',
  error: '异常',
  high: '严重',
}

export default function NotificationBell() {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<Notification[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [readError, setReadError] = useState('')
  const rootRef = useRef<HTMLDivElement | null>(null)

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      setItems(toArray<Notification>(await opsApi.notifications()))
      setState('ready')
    } catch (e) {
      setError(e instanceof Error ? e.message : '通知加载失败')
      setState('error')
    }
  }, [])

  // 首屏加载一次，拿到未读数用于铃铛角标
  useEffect(() => {
    void load()
  }, [load])

  // 打开时刷新：切回标签页 / 别的模块刚下发任务时能看到最新
  useEffect(() => {
    if (open) void load()
  }, [open, load])

  // 点面板外 / Esc 关闭
  useEffect(() => {
    if (!open) return
    const onDocDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDocDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const markRead = async (id: number) => {
    setReadError('')
    const prev = items
    setItems((list) => list.map((n) => (n.id === id ? { ...n, is_read: true } : n)))
    try {
      await opsApi.readNotification(id)
    } catch (e) {
      setItems(prev)
      setReadError(e instanceof Error ? e.message : '标记已读失败')
    }
  }

  const markAllRead = async () => {
    setReadError('')
    const prev = items
    const unreadIds = prev.filter((n) => !n.is_read).map((n) => n.id)
    if (unreadIds.length === 0) return
    setItems((list) => list.map((n) => (n.is_read ? n : { ...n, is_read: true })))
    try {
      for (const id of unreadIds) {
        await opsApi.readNotification(id)
      }
    } catch (e) {
      setItems(prev)
      setReadError(e instanceof Error ? e.message : '全部已读失败')
    }
  }

  const unread = items.filter((n) => !n.is_read).length

  return (
    <div className="notif" ref={rootRef}>
      <button
        className={`icon-btn${open ? ' icon-btn--active' : ''}`}
        onClick={() => setOpen((v) => !v)}
        aria-label={unread > 0 ? `通知，${unread} 条未读` : '通知'}
        aria-expanded={open}
        aria-haspopup="dialog"
        title="通知"
        type="button"
      >
        <IconBell />
        {unread > 0 ? <span className="notif__badge" aria-hidden="true">{unread > 99 ? '99+' : unread}</span> : null}
      </button>

      {open ? (
        <div className="notif__panel" role="dialog" aria-label="通知列表">
          <div className="notif__head">
            <div>
              <div className="notif__title">通知</div>
              <div className="notif__sub">
                {items.length} 条 · 未读 <span className="num">{unread}</span>
              </div>
            </div>
            {unread > 0 ? (
              <button className="btn btn--ghost btn--sm" onClick={() => void markAllRead()} type="button">
                全部已读
              </button>
            ) : null}
          </div>

          <div className="notif__body">
            {state === 'loading' ? <Loading rows={4} /> : null}
            {state === 'error' ? (
              <div className="notif__err">
                <span>{error}</span>
                <button className="btn btn--sm" onClick={() => void load()} type="button">
                  重试
                </button>
              </div>
            ) : null}
            {state === 'ready' && items.length === 0 ? <Empty>暂无通知</Empty> : null}
            {readError ? (
              <div className="notif__err" role="alert">
                <span>{readError}</span>
              </div>
            ) : null}
            {state === 'ready' && items.length > 0 ? (
              <ul className="notif__list">
                {items.map((n) => (
                  <li key={n.id} className={`notif__item${n.is_read ? '' : ' notif__item--unread'}`}>
                    <div className="notif__item-head">
                      <Pill tone={LEVEL_TONE(n.level)}>{LEVEL_ZH[n.level] ?? n.level}</Pill>
                      {n.is_read ? null : <span className="dot notif__dot" title="未读" aria-hidden="true" />}
                      <span className="notif__time num">{fmtTime(n.created_at)}</span>
                    </div>
                    <div className="notif__item-title">{n.title}</div>
                    {n.content ? <div className="notif__item-body">{n.content}</div> : null}
                    {n.is_read ? null : (
                      <button className="link-btn notif__read" onClick={() => void markRead(n.id)} type="button">
                        标为已读
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  )
}
