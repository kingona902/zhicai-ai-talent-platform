/**
 * 侧边导航配置 + 按权限过滤。
 *
 * `perm` 与后端 `require_perm(...)` 用的是同一套权限码：菜单可见性只是
 * 「别让人看见自己进不去的门」，真正的拦截仍在后端——前端过滤不能当权限用。
 *
 * 不填 `perm` 的项对所有已登录用户可见（例如平台总览）。
 */
import {
  IconBook,
  IconChart,
  IconChat,
  IconClipboard,
  IconFlow,
  IconHome,
  IconLayers,
  IconShield,
  IconSpark,
  IconTarget,
  IconUsers,
} from './icons'

export interface NavItem {
  to: string
  label: string
  icon: (p: { width?: number; height?: number }) => JSX.Element
  count?: number
  /** 进入该模块所需权限码；缺省 = 所有登录用户可见 */
  perm?: string
  /** 这些角色不显示、也不能从地址直接进入（员工不看公司总览和全员档案） */
  hideFor?: string[]
}

export interface NavGroup {
  label: string
  items: NavItem[]
  /**
   * 该组可折叠，且默认收起（仅对列出的角色生效）。
   *
   * 用途：超管的本职是系统维护，人才管理只是低频兜底，常驻展开会白占
   * 侧边栏一大块；然而又不能直接砍掉权限（出问题时还得能进去）。
   * 折成一行、默认收起，需要时点开——既不占地方，也不丢能力。
   */
  collapsibleFor?: string[]
}

export const NAV_GROUPS: NavGroup[] = [
  {
    label: '概览',
    items: [{ to: '/', label: '平台总览', icon: IconHome, hideFor: ['employee'] }],
  },
  {
    // 员工视角的主场：分到自己头上的待办。权限只要 assess:read / train:read，
    // 普通员工角色就有，所以这两个入口对所有登录用户可见
    label: '我的事务',
    items: [
      { to: '/my-exams', label: '我的考试', icon: IconClipboard, perm: 'assess:read' },
      { to: '/my-learning', label: '我的学习', icon: IconBook, perm: 'train:read' },
    ],
  },
  {
    label: '人才管理',
    // 超管默认收起：本职是运维，业务模块低频，折成一行不占地方
    collapsibleFor: ['admin'],
    items: [
      { to: '/talents', label: '人才档案', icon: IconUsers, perm: 'talent:read', hideFor: ['employee'] },
      { to: '/talents/pool', label: '跨部门找人', icon: IconUsers, perm: 'talent:pool_read' },
      { to: '/talents/import', label: '简历智能解析', icon: IconClipboard, perm: 'talent:write' },
      { to: '/assessments', label: 'AI 测评', icon: IconTarget, perm: 'assess:manage' },
      { to: '/matches', label: '岗位匹配', icon: IconLayers, perm: 'match:manage' },
      { to: '/training', label: '智能培训', icon: IconBook, perm: 'train:read', hideFor: ['employee'] },
    ],
  },
  {
    label: 'AI 能力',
    items: [
      { to: '/knowledge', label: '知识库问答', icon: IconChat, perm: 'kb:read' },
      { to: '/analytics', label: '自然语言问数', icon: IconChart, perm: 'data:query' },
      // Agent 运行 / Skills 编排属平台级操作，仅 ai:admin；页面内部另有只读降级兜底
      { to: '/skills', label: 'Skills 编排', icon: IconFlow, perm: 'ai:admin' },
      { to: '/platform', label: 'AI 中台', icon: IconShield, perm: 'ai:admin' },
    ],
  },
  {
    label: '系统',
    // 运维与日志页同时暴露系统配置，按 system:config 收口（仅系统管理员）
    items: [
      { to: '/org', label: '组织架构', icon: IconLayers, perm: 'org:manage' },
      { to: '/users', label: '用户管理', icon: IconUsers, perm: 'ai:admin' },
      { to: '/ops', label: '运维与日志', icon: IconShield, perm: 'system:config' },
    ],
  },
]

/** 按权限过滤导航；整组都被过滤掉时，组标题一并不显示。 */
export function filterNavGroups(
  groups: NavGroup[],
  hasPerm: (perm: string) => boolean,
  role?: string,
): NavGroup[] {
  return groups
    .map((g) => ({
      ...g,
      items: g.items.filter(
        (it) => (!it.perm || hasPerm(it.perm)) && !(role && it.hideFor?.includes(role)),
      ),
    }))
    .filter((g) => g.items.length > 0)
}

/**
 * 按角色调整分组顺序。
 *
 * 系统管理员的本职是系统维护（组织架构、用户、运维审计），人才管理只是
 * 少数情况下的业务兜底，所以「系统」排在「人才管理」之前。别让一个人
 * 每天上班先看到自己不该常去的模块——导航顺序本身就是职责提示。
 *
 * 只改顺序、不改可见性：权限该拦的仍由 filterNavGroups 与后端拦。
 */
const PRIORITY_BY_ROLE: Record<string, string[]> = {
  admin: ['概览', '系统', 'AI 能力', '人才管理', '我的事务'],
}

export function orderNavGroups(groups: NavGroup[], role?: string): NavGroup[] {
  const priority = role ? PRIORITY_BY_ROLE[role] : undefined
  if (!priority) return groups
  const rank = (label: string) => {
    const i = priority.indexOf(label)
    // 未列出的组排最后，保持原有相对顺序（sort 是稳定的）
    return i === -1 ? priority.length : i
  }
  return [...groups].sort((a, b) => rank(a.label) - rank(b.label))
}

/* ------------------------------------------------------------------ */
/* 可折叠分组：状态存 localStorage，刷新/重登后仍记得「收着」           */
/* ------------------------------------------------------------------ */

/** localStorage 键：一组组标题存收起状态，换用户不串味 */
const COLLAPSE_KEY = 'nav.collapsed.v1'

type CollapseMap = Record<string, boolean>

function readCollapseMap(): CollapseMap {
  try {
    const raw = window.localStorage.getItem(COLLAPSE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? (parsed as CollapseMap) : {}
  } catch {
    // localStorage 被禁用 / 内容被改坏：退回「没有记录」，按默认走
    return {}
  }
}

function writeCollapseMap(map: CollapseMap): void {
  try {
    window.localStorage.setItem(COLLAPSE_KEY, JSON.stringify(map))
  } catch {
    // 隐私模式等写入失败：折叠仍然生效，只是不记忆，不影响使用
  }
}

/** 该组对这个角色是否可折叠 */
export function isCollapsible(group: NavGroup, role?: string): boolean {
  if (!role || !group.collapsibleFor) return false
  return group.collapsibleFor.includes(role)
}

/**
 * 该组当前是否收起。
 *
 * 优先级：用户手动记录 > 配置默认（可折叠即默认收起）。
 * 手动记录按「组标题」存，不按角色——同一个人换角色时，
 * 他手动收过的组仍然是收着的，符合直觉。
 */
export function isGroupCollapsed(group: NavGroup, role?: string, map?: CollapseMap): boolean {
  if (!isCollapsible(group, role)) return false
  const stored = (map ?? readCollapseMap())[group.label]
  return stored === undefined ? true : stored
}

/** 切换某组的收起状态并落盘，返回切换后的状态 */
export function toggleGroupCollapsed(group: NavGroup, role?: string): boolean {
  if (!isCollapsible(group, role)) return false
  const map = readCollapseMap()
  const next = !isGroupCollapsed(group, role, map)
  writeCollapseMap({ ...map, [group.label]: next })
  return next
}

/** 供测试/调试：清掉折叠记忆，恢复默认 */
export function resetCollapseMemory(): void {
  try {
    window.localStorage.removeItem(COLLAPSE_KEY)
  } catch {
    // 忽略
  }
}

/** 找出当前路径所属的导航项（最长前缀匹配，供路由守卫用）。 */
export function findNavItem(pathname: string): NavItem | undefined {
  let best: NavItem | undefined
  for (const g of NAV_GROUPS) {
    for (const it of g.items) {
      const hit =
        it.to === '/' ? pathname === '/' : pathname === it.to || pathname.startsWith(it.to + '/')
      if (hit && (!best || it.to.length > best.to.length)) best = it
    }
  }
  return best
}

/**
 * 子路由权限覆盖。
 *
 * `findNavItem` 按最长前缀匹配，会把详情/作答页归到列表页的权限上：
 * `/assessments/123` → `/assessments`（assess:manage）。但「作答分到自己
 * 头上的测评」本来就是员工该做的事，只需要 assess:read；被 assess:manage
 * 挡在门外会让「下发 → 员工作答」这条闭环直接断掉。
 *
 * 这里显式声明需要降权的子路由。数据安全不依赖它——后端
 * `list_tasks` 有 `apply_scope`，employee 只能捞到自己的任务，
 * 拿别人的 taskId 也找不到记录。
 */
const SUB_ROUTE_PERMS: Array<{ test: RegExp; perm: string }> = [
  { test: /^\/assessments\/[^/]+$/, perm: 'assess:read' },
]

/** 当前路径实际需要的权限：先查子路由覆盖，再回退到最长前缀匹配的菜单项。 */
export function routeGuard(pathname: string): { perm?: string; label?: string; hideFor?: string[] } {
  for (const rule of SUB_ROUTE_PERMS) {
    if (rule.test.test(pathname)) {
      return { perm: rule.perm, label: findNavItem(pathname)?.label }
    }
  }
  const item = findNavItem(pathname)
  return { perm: item?.perm, label: item?.label, hideFor: item?.hideFor }
}
