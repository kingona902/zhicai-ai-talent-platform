import { NavLink, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { useAuth } from '../store/auth'
import {
  NAV_GROUPS,
  filterNavGroups,
  orderNavGroups,
  routeGuard,
  isCollapsible,
  isGroupCollapsed,
  toggleGroupCollapsed,
  findNavItem,
} from './nav'
import { Empty } from './ui'
import NotificationBell from './NotificationBell'
import {
  IconArrowDown,
  IconArrowRight,
  IconLogout,
  IconMenu,
} from './icons'

function BrandMark() {
  return (
    <div className="brand">
      <svg className="brand__mark" viewBox="0 0 32 32" fill="none" aria-hidden="true">
        <path
          d="M6 24.5 16 5l10 19.5"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path d="M10.4 24.5h11.2" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
        <circle cx="16" cy="17" r="2.6" fill="currentColor" />
      </svg>
      <div>
        <div className="brand__name">智才</div>
        <div className="brand__sub">AI 数字化人才平台</div>
      </div>
    </div>
  )
}

export default function Shell({ children }: { children: React.ReactNode }) {
  const { user, clear, hasPerm } = useAuth()
  const nav = useNavigate()
  const loc = useLocation()
  const [drawer, setDrawer] = useState(false)

  useEffect(() => {
    setDrawer(false)
  }, [loc.pathname])

  const logout = () => {
    clear()
    nav('/login', { replace: true })
  }

  // 只显示当前角色真正进得去的模块（perm 与后端 require_perm 同一套权限码）
  // 顺序再按角色调整：超管把「系统」提到「人才管理」之前，让导航贴合本职
  const groups = orderNavGroups(filterNavGroups(NAV_GROUPS, hasPerm, user?.role), user?.role)
  // 直接敲 URL 进来的情况：当前页面对应模块有权限要求且不满足 → 不渲染业务页面
  // 注意要走 routeGuard 而不是最长前缀匹配，否则 /assessments/:taskId 会被
  // 列表页的 assess:manage 挡住，员工打不开自己的作答页
  const guard = routeGuard(loc.pathname)
  const hiddenForRole = Boolean(user?.role && guard.hideFor?.includes(user.role))
  const blocked = hiddenForRole || Boolean(guard.perm && !hasPerm(guard.perm))

  // 折叠状态：真源在 localStorage（刷新/重登后仍记得），这里用 state 镜像一份
  // 触发重渲染。不直接把 localStorage 当 state 用，是因为它不参与 React 更新。
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})

  // 分组或角色变了（登录、切账号）时，从 localStorage 重新读一遍
  useEffect(() => {
    const map: Record<string, boolean> = {}
    for (const g of groups) {
      if (isCollapsible(g, user?.role)) map[g.label] = isGroupCollapsed(g, user?.role)
    }
    setCollapsed(map)
    // groups 每次渲染都是新数组，用它的标签串做稳定依赖
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.role, groups.map((g) => g.label).join('|')])

  const toggleGroup = (label: string) => {
    const g = groups.find((x) => x.label === label)
    if (!g) return
    const next = toggleGroupCollapsed(g, user?.role)
    setCollapsed((prev) => ({ ...prev, [label]: next }))
  }

  // 当前页面落在被收起的组里 → 自动展开该组，否则用户点进子页却看不到高亮项
  const activeGroupLabel = findNavItem(loc.pathname)?.label
  const activeGroup = groups.find((g) => g.items.some((it) => it.label === activeGroupLabel))
  const isCollapsedFor = (g: { label: string }) => {
    if (!isCollapsible(g as never, user?.role)) return false
    // 当前页在这个组里时强制展开（只影响显示，不改用户存的偏好）
    if (activeGroup && activeGroup.label === g.label) return false
    return collapsed[g.label] !== false
  }

  if (user?.role === 'employee' && loc.pathname === '/') {
    return <Navigate to="/my-exams" replace />
  }

  return (
    <div className="shell">
      <aside className={drawer ? 'shell__aside shell__aside--open' : 'shell__aside'}>
        <BrandMark />
        <nav className="nav">
          {groups.map((g) => {
            const collapsible = isCollapsible(g, user?.role)
            const isCollapsed = isCollapsedFor(g)
            return (
              <div key={g.label}>
                {collapsible ? (
                  <button
                    type="button"
                    className={`nav__group-label nav__group-toggle${isCollapsed ? ' nav__group-toggle--collapsed' : ''}`}
                    onClick={() => toggleGroup(g.label)}
                    aria-expanded={!isCollapsed}
                    aria-controls={`nav-group-${g.label}`}
                    title={isCollapsed ? `展开「${g.label}」` : `收起「${g.label}」`}
                  >
                    <span>{g.label}</span>
                    {isCollapsed ? <IconArrowRight /> : <IconArrowDown />}
                  </button>
                ) : (
                  <div className="nav__group-label">{g.label}</div>
                )}
                {isCollapsed ? null : (
                  <div id={`nav-group-${g.label}`}>
                    {g.items.map((it) => {
                      const Icon = it.icon
                      return (
                        <NavLink
                          key={it.to}
                          to={it.to}
                          end={it.to === '/'}
                          className={({ isActive }) => `nav__item${isActive ? ' nav__item--active' : ''}`}
                        >
                          <Icon />
                          <span>{it.label}</span>
                          {it.count ? <span className="nav__count">{it.count}</span> : null}
                        </NavLink>
                      )
                    })}
                  </div>
                )}
              </div>
            )
          })}
        </nav>
        <div className="shell__aside-foot">
          <div className="user-row">
            <div className="avatar">{(user?.name || '用').slice(0, 1)}</div>
            <div style={{ minWidth: 0 }}>
              <div className="user-row__name">{user?.name || '未登录'}</div>
              <div className="user-row__role">{user?.role_name || ''}</div>
            </div>
            <button className="icon-btn" style={{ marginLeft: 'auto' }} onClick={logout} title="退出登录" aria-label="退出登录">
              <IconLogout />
            </button>
          </div>
        </div>
      </aside>

      <div className="shell__main">
        <header className="shell__topbar">
          <button className="icon-btn" onClick={() => setDrawer((v) => !v)} aria-label="打开导航">
            <IconMenu />
          </button>
          {/* 搜索框、AI 助手仍无实现，先不放；通知铃铛已可用，故放回。
              通知是跨模块的个人待办，属于全局信息，归顶栏。 */}
          <div className="topbar__spacer" />
          <NotificationBell />
        </header>
        <main className="shell__sheet">
          {blocked ? (
            <Empty>
              当前账号未开通「{guard.label}」模块，如需使用请联系系统管理员调整角色权限。
            </Empty>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  )
}
