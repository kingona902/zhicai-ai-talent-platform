/**
 * 本次改动专项验证：①通知铃铛迁移到顶栏 ②超管导航顺序对调。
 *
 * 用 jsdom + createRoot 做**真实挂载**（不是 renderToStaticMarkup）。
 * 原因：zustand 走 useSyncExternalStore，SSR 渲染拿的是 getServerSnapshot
 * （store 初始态），user 永远为 null，角色相关逻辑测不出来。真实挂载才会
 * 走 getSnapshot 读当前态，和浏览器行为一致。
 *
 * MessageChannel 必须用 jsdom 原生实现：React 调度器靠它投递任务，
 * 手写空实现会让渲染永远排不上队（innerHTML 为空），得不出结论。
 */
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const testCode = fs.readFileSync(path.join(dist, '__test.js'), 'utf8')

const { JSDOM } = await import('jsdom')
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
  url: 'http://127.0.0.1:5180/',
  pretendToBeVisual: true,
})
const w = dom.window

const sandbox = {
  console: { log() {}, warn() {}, error() {}, info() {} },
  window: w,
  document: w.document,
  navigator: w.navigator,
  location: w.location,
  history: w.history,
  localStorage: w.localStorage,
  sessionStorage: w.sessionStorage,
  HTMLElement: w.HTMLElement,
  HTMLInputElement: w.HTMLInputElement,
  Element: w.Element,
  Node: w.Node,
  Event: w.Event,
  CustomEvent: w.CustomEvent,
  MutationObserver: w.MutationObserver,
  getComputedStyle: w.getComputedStyle,
  requestAnimationFrame: (cb) => setTimeout(() => cb(Date.now()), 16),
  cancelAnimationFrame: clearTimeout,
  setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
  // 关键：用 jsdom 原生 MessageChannel，别手写空壳
  MessageChannel: w.MessageChannel,
  ResizeObserver: class { observe() {} unobserve() {} disconnect() {} },
  IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
  performance: w.performance,
  URL, URLSearchParams, TextEncoder, TextDecoder, Headers, Request, Response, AbortController,
  fetch: async () => ({ ok: false, status: 401, text: async () => '{"code":"AUTH"}', json: async () => ({ code: 'AUTH' }) }),
  structuredClone: (v) => JSON.parse(JSON.stringify(v)),
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('ascii'),
  Blob: class {},
  FormData: w.FormData,
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
}
sandbox.self = sandbox
sandbox.globalThis = sandbox

const ctx = vm.createContext(sandbox)
vm.runInContext(testCode, ctx, { filename: '__test.js', timeout: 30000 })

const ex = sandbox.__app_test__
const { React, MemoryRouter, renderToStaticMarkup, Shell, NotificationBell, Ops, createRoot,
  NAV_GROUPS, filterNavGroups, orderNavGroups, useAuth } = ex
const h = React.createElement

let pass = 0
let fail = 0
const check = (name, actual, expected) => {
  const ok = String(actual) === String(expected)
  if (ok) pass++
  else fail++
  console.log(`  ${ok ? '✅' : '❌'} ${name.padEnd(48)} 期望 ${String(expected).padEnd(8)} 实际 ${actual}`)
}
const checkTrue = (name, cond, detail = '') => {
  if (cond) pass++
  else fail++
  console.log(`  ${cond ? '✅' : '❌'} ${name}${detail ? '  ' + detail : ''}`)
}

const GROUP_LABELS = ['概览', '我的事务', '人才管理', 'AI 能力', '系统']

/** 真实挂载整壳，返回渲染出的 HTML */
async function mountShell() {
  const container = w.document.getElementById('root')
  container.innerHTML = ''
  const rootObj = createRoot(container)
  rootObj.render(h(MemoryRouter, { initialEntries: ['/'] }, h(Shell, null, h('div', null, '内容'))))
  // 等 React 调度器把渲染任务投递完（MessageChannel → 宏任务）
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 25))
    if (container.innerHTML.length > 500) break
  }
  const html = container.innerHTML
  rootObj.unmount()
  return html
}

/**
 * 从渲染结果里读出导航分组顺序。
 *
 * 两种分组标题并存：
 *   - 普通组   <div class="nav__group-label">概览</div>
 *   - 可折叠组 <button class="nav__group-label nav__group-toggle">…<span>人才管理</span>…</button>
 * 后者标题在 <span> 里，所以不能只匹配 `nav__group-label">标题`，
 * 统一按「标题文本最早出现的位置」比即可。
 */
function readGroupOrder(html) {
  return GROUP_LABELS
    .map((l) => ({ l, at: html.indexOf(l) }))
    .filter((x) => x.at !== -1)
    .sort((a, b) => a.at - b.at)
    .map((x) => x.l)
}

/** 真实挂载运维页（不经 Shell，单独验证页面本身） */
async function mountOps() {
  const container = w.document.getElementById('root')
  container.innerHTML = ''
  const rootObj = createRoot(container)
  rootObj.render(h(MemoryRouter, { initialEntries: ['/ops'] }, h(Ops)))
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 25))
    if (container.innerHTML.length > 500) break
  }
  const html = container.innerHTML
  rootObj.unmount()
  return html
}

// 与后端 roles 表一致的权限码；admin 走 '*' 全放行
const ROLE_PERMS = {
  admin: '*',
  hr: ['ai:use', 'assess:manage', 'assess:read', 'data:query', 'kb:manage', 'kb:read',
    'match:manage', 'match:read', 'org:manage', 'org:read', 'report:export', 'report:read',
    'system:log', 'talent:export', 'talent:manage', 'talent:pool_read', 'talent:read',
    'talent:write', 'train:manage', 'train:read'],
  manager: ['ai:use', 'assess:manage', 'assess:read', 'kb:read', 'match:read', 'org:read',
    'report:read', 'talent:pool_read', 'talent:read', 'talent:write', 'train:manage', 'train:read'],
  employee: ['ai:use', 'assess:read', 'kb:read', 'talent:read', 'train:read'],
}
const hasPermOf = (role) => (perm) => ROLE_PERMS[role] === '*' || ROLE_PERMS[role].includes(perm)
const orderOf = (role) =>
  orderNavGroups(filterNavGroups(NAV_GROUPS, hasPermOf(role)), role).map((g) => g.label)

const USERS = {
  admin: { id: 1, username: 'admin', name: '系统管理员', role: 'admin', role_name: '系统管理员', perms: ['*'] },
  hr: { id: 2, username: 'hr', name: '王秀英', role: 'hr', role_name: 'HR 专员', perms: ROLE_PERMS.hr },
}
const loginAs = (role) => useAuth.setState({ user: USERS[role], token: 'fake-token', loading: false })

// ============ 一、导航顺序纯函数 ============
console.log('='.repeat(76))
console.log('一、导航分组顺序（纯函数）')
console.log('='.repeat(76))

const adminOrder = orderOf('admin')
console.log(`  admin 顺序：${adminOrder.join(' → ')}`)
checkTrue('admin：「系统」排在「人才管理」之前',
  adminOrder.indexOf('系统') < adminOrder.indexOf('人才管理'),
  `(系统@${adminOrder.indexOf('系统')} < 人才管理@${adminOrder.indexOf('人才管理')})`)
check('admin：第一组「概览」', adminOrder[0], '概览')
check('admin：第二组「系统」', adminOrder[1], '系统')

for (const role of ['hr', 'manager', 'employee']) {
  const order = orderOf(role)
  const raw = filterNavGroups(NAV_GROUPS, hasPermOf(role)).map((g) => g.label)
  check(`${role}：顺序与默认一致`, order.join(','), raw.join(','))
  const hasT = order.includes('人才管理')
  const hasS = order.includes('系统')
  if (hasT && hasS) {
    checkTrue(`${role}：「人才管理」仍在「系统」之前`, order.indexOf('人才管理') < order.indexOf('系统'))
  }
}

for (const role of ['admin', 'hr', 'manager', 'employee']) {
  const before = filterNavGroups(NAV_GROUPS, hasPermOf(role))
  const after = orderNavGroups(before, role)
  const flatBefore = before.flatMap((g) => g.items.map((i) => i.label)).sort().join(',')
  const flatAfter = after.flatMap((g) => g.items.map((i) => i.label)).sort().join(',')
  check(`${role}：排序后菜单项集合不变`, flatAfter, flatBefore)
}

// ============ 二、铃铛组件渲染 ============
console.log()
console.log('='.repeat(76))
console.log('二、通知铃铛组件')
console.log('='.repeat(76))

const bellHtml = renderToStaticMarkup(h(MemoryRouter, { initialEntries: ['/'] }, h(NotificationBell)))
console.log(`  渲染长度：${bellHtml.length} 字符`)
checkTrue('铃铛按钮容器存在', bellHtml.includes('class="notif"'), bellHtml.slice(0, 80))
checkTrue('铃铛 SVG 图标存在', /<svg/.test(bellHtml))
checkTrue('aria-label 含「通知」', bellHtml.includes('aria-label="通知"'))
checkTrue('默认收起（无面板 DOM）', !bellHtml.includes('notif__panel'))
checkTrue('带 aria-haspopup', bellHtml.includes('aria-haspopup'))

// ============ 三、真实挂载整壳 ============
console.log()
console.log('='.repeat(76))
console.log('三、整壳真实挂载（createRoot，等价浏览器 getSnapshot）')
console.log('='.repeat(76))

loginAs('admin')
console.log(`  zustand user.role = ${useAuth.getState().user?.role}`)
const adminHtml = await mountShell()
console.log(`  admin 渲染长度：${adminHtml.length} 字符`)
checkTrue('挂载成功（长度 > 500）', adminHtml.length > 500)

const mountedAdminOrder = readGroupOrder(adminHtml)
console.log(`  admin 实际分组顺序：${mountedAdminOrder.join(' → ')}`)
checkTrue('admin 渲染：「系统」在「人才管理」之前',
  mountedAdminOrder.indexOf('系统') < mountedAdminOrder.indexOf('人才管理'))
checkTrue('admin 渲染：顶栏含铃铛', adminHtml.includes('notif'))

const idxOrg = adminHtml.indexOf('组织架构')
// 超管默认把「人才管理」折成一行，子项不渲染，所以改用折叠条标题定位
const idxTalentTitle = adminHtml.indexOf('nav__group-toggle')
console.log(`  组织架构@${idxOrg}  人才管理折叠条@${idxTalentTitle}`)
checkTrue('admin 渲染：「系统」组内容先于「人才管理」组标题',
  idxOrg !== -1 && idxTalentTitle !== -1 && idxOrg < idxTalentTitle)

loginAs('hr')
const hrHtml = await mountShell()
const mountedHrOrder = readGroupOrder(hrHtml)
console.log(`  hr 实际分组顺序：${mountedHrOrder.join(' → ')}`)
checkTrue('hr 渲染：「人才管理」仍在「系统」之前',
  mountedHrOrder.indexOf('人才管理') < mountedHrOrder.indexOf('系统'))
checkTrue('hr 渲染：顶栏也含铃铛（通知对所有角色可见）', hrHtml.includes('notif'))

// ============ 四、运维页已移除通知面板 ============
console.log()
console.log('='.repeat(76))
console.log('四、运维页（/ops）不再承载通知')
console.log('='.repeat(76))

loginAs('admin')
const opsHtml = await mountOps()
console.log(`  Ops 渲染长度：${opsHtml.length} 字符`)
checkTrue('Ops 页面挂载成功', opsHtml.length > 500)
checkTrue('Ops 标题为「运维与日志」', opsHtml.includes('运维与日志'))
checkTrue('Ops 含操作日志面板', opsHtml.includes('操作日志'))
checkTrue('Ops 含审计日志面板', opsHtml.includes('审计日志'))
// 关键：通知面板已从运维页移除
checkTrue('Ops 不再含通知面板标题', !opsHtml.includes('panel__title">通知'))
checkTrue('Ops 副标题不再显示「未读通知」', !opsHtml.includes('未读通知'))
// 行级：通知内容不应出现在页面里
checkTrue('Ops 未渲染通知列表项', !opsHtml.includes('notif__item'))
// 通知胶囊来自 ui.Pill，测的是通知专属文案
checkTrue('Ops 未出现「全部已读」按钮', !opsHtml.includes('全部已读'))

console.log()
console.log('='.repeat(76))
console.log(`${pass}/${pass + fail} 通过${fail ? `，${fail} 项失败` : ''}`)
console.log('='.repeat(76))
process.exit(fail === 0 ? 0 : 1)
