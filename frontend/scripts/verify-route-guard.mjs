/**
 * 第 0 步专项验证：路由守卫 / 菜单可见性矩阵。
 *
 * 背景：修复前 `/assessments/:taskId`（员工作答页）被最长前缀匹配归到
 * `/assessments`（assess:manage），employee 只有 assess:read，被守卫挡住，
 * 「下发 → 员工作答」闭环断掉。本脚本验证 routeGuard 修正后的行为。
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
  console,
  window: w,
  document: w.document,
  navigator: w.navigator,
  location: { href: 'http://127.0.0.1:5180/', origin: 'http://127.0.0.1:5180', pathname: '/', search: '', hash: '', replace() {} },
  history: { pushState() {}, replaceState() {}, back() {}, forward() {} },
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
  MessageChannel: class { constructor() { const p = { postMessage() {}, start() {}, close() {} }; this.port1 = p; this.port2 = p } },
  ResizeObserver: class { observe() {} unobserve() {} disconnect() {} },
  IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
  performance: { now: () => Date.now() },
  URL, URLSearchParams, TextEncoder, TextDecoder, Headers, Request, Response, AbortController,
  fetch: async () => ({ ok: false, status: 401, text: async () => '{"code":"AUTH"}', json: async () => ({ code: 'AUTH' }) }),
  structuredClone: (v) => JSON.parse(JSON.stringify(v)),
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('ascii'),
  Blob: class {}, FormData: w.FormData,
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
}
sandbox.self = sandbox
sandbox.globalThis = sandbox

const ctx = vm.createContext(sandbox)
vm.runInContext(testCode, ctx, { filename: '__test.js', timeout: 30000 })

const ex = sandbox.__app_test__
const { routeGuard, filterNavGroups, NAV_GROUPS } = ex

// 与后端 roles 表一致的角色 → 权限码（admin 在 hasPerm 里直接放行，这里也放行）
const ROLE_PERMS = {
  admin: '*',
  hr: ['ai:use', 'assess:manage', 'assess:read', 'data:query', 'kb:manage', 'kb:read', 'match:manage', 'match:read', 'org:manage', 'org:read', 'report:export', 'report:read', 'system:log', 'talent:export', 'talent:manage', 'talent:pool_read', 'talent:read', 'talent:write', 'train:manage', 'train:read'],
  manager: ['ai:use', 'assess:manage', 'assess:read', 'kb:read', 'match:read', 'org:read', 'report:read', 'talent:pool_read', 'talent:read', 'talent:write', 'train:manage', 'train:read'],
  employee: ['ai:use', 'assess:read', 'kb:read', 'talent:read', 'train:read'],
}
const hasPermOf = (role) => (perm) => ROLE_PERMS[role] === '*' || ROLE_PERMS[role].includes(perm)

let pass = 0
let fail = 0
const check = (name, actual, expected) => {
  const ok = actual === expected
  if (ok) pass++
  else fail++
  console.log(`  ${ok ? '✅' : '❌'} ${name.padEnd(52)} 期望 ${String(expected).padEnd(5)} 实际 ${actual}`)
}

console.log('='.repeat(78))
console.log('一、routeGuard 权限判定（核心 bug 修复点）')
console.log('='.repeat(78))

// 修复前：/assessments/123 → assess:manage；修复后：assess:read
check('routeGuard("/assessments/123").perm', routeGuard('/assessments/123').perm, 'assess:read')
check('routeGuard("/assessments/123").label', routeGuard('/assessments/123').label, 'AI 测评')
check('routeGuard("/assessments").perm 保持 assess:manage', routeGuard('/assessments').perm, 'assess:manage')
check('routeGuard("/training/plans/7").perm 保持 train:read', routeGuard('/training/plans/7').perm, 'train:read')
check('routeGuard("/training").perm 保持 train:read', routeGuard('/training').perm, 'train:read')
check('routeGuard("/skills").perm 保持 ai:admin', routeGuard('/skills').perm, 'ai:admin')
check('routeGuard("/ops").perm 保持 system:config', routeGuard('/ops').perm, 'system:config')
check('routeGuard("/").perm 无要求', routeGuard('/').perm, undefined)
check('routeGuard("/talents/5").perm 为本部门档案 talent:read', routeGuard('/talents/5').perm, 'talent:read')
check('routeGuard("/talents/pool").perm 为跨部门找人', routeGuard('/talents/pool').perm, 'talent:pool_read')

console.log()
console.log('='.repeat(78))
console.log('二、模拟 Shell 的 blocked 判定（角色 × 路径）')
console.log('='.repeat(78))

const blockedFor = (role, pathname) => {
  const g = routeGuard(pathname)
  if (g.hideFor && g.hideFor.includes(role)) return true
  return Boolean(g.perm && !hasPermOf(role)(g.perm))
}

// 关键场景：员工打开分到自己头上的测评任务 → 必须能进
check('employee 访问 /assessments/123（员工作答页）', blockedFor('employee', '/assessments/123'), false)
check('employee 访问 /training/plans/7（培训详情）', blockedFor('employee', '/training/plans/7'), false)

// 不该放行的依然挡住
check('employee 访问 /assessments（管理列表）仍被挡', blockedFor('employee', '/assessments'), true)
check('employee 访问 /skills 仍被挡', blockedFor('employee', '/skills'), true)
check('employee 访问 /ops 仍被挡', blockedFor('employee', '/ops'), true)
check('employee 访问 /talents/5 仍被挡', blockedFor('employee', '/talents/5'), true)
check('employee 访问 /（平台总览）被挡，改去我的考试', blockedFor('employee', '/'), true)
check('manager 访问 /talents 放行', blockedFor('manager', '/talents'), false)

// 其他角色不受影响
check('hr 访问 /assessments 放行', blockedFor('hr', '/assessments'), false)
check('hr 访问 /skills 仍被挡', blockedFor('hr', '/skills'), true)
check('manager 访问 /assessments/123 放行', blockedFor('manager', '/assessments/123'), false)
check('admin 访问任意路径均放行（hasPerm 放行 admin）', blockedFor('admin', '/ops'), false)

console.log()
console.log('='.repeat(78))
console.log('三、菜单可见性矩阵（含第 1 步新增的「我的事务」组）')
console.log('='.repeat(78))
for (const role of ['admin', 'hr', 'manager', 'employee']) {
  const groups = filterNavGroups(NAV_GROUPS, hasPermOf(role), role)
  const items = groups.flatMap((g) => g.items)
  console.log(`  ${role.padEnd(9)} 可见 ${String(items.length).padStart(2)} 项: ${items.map((i) => i.label).join('、')}`)
}
const menuCount = (role) => filterNavGroups(NAV_GROUPS, hasPermOf(role), role).flatMap((g) => g.items).length
check('admin 菜单项数', menuCount('admin'), 14)
check('hr 菜单项数', menuCount('hr'), 11)
check('manager 菜单项数', menuCount('manager'), 9)
check('employee 菜单只剩考试、学习和知识库', menuCount('employee'), 3)

// 「我的事务」组对 employee 必须可见，且组标题不能被过滤掉
const empGroups = filterNavGroups(NAV_GROUPS, hasPermOf('employee'), 'employee')
const mine = empGroups.find((g) => g.label === '我的事务')
check('employee 能看到「我的事务」组', Boolean(mine), true)
check('「我的事务」组有 2 项', mine?.items.length ?? 0, 2)

console.log()
console.log('='.repeat(78))
console.log('四、新增路由守卫判定')
console.log('='.repeat(78))
check('routeGuard("/my-exams").perm', routeGuard('/my-exams').perm, 'assess:read')
check('routeGuard("/my-learning").perm', routeGuard('/my-learning').perm, 'train:read')
check('employee 访问 /my-exams 放行', blockedFor('employee', '/my-exams'), false)
check('employee 访问 /my-learning 放行', blockedFor('employee', '/my-learning'), false)

console.log()
console.log('='.repeat(78))
console.log('五、新页面可渲染（renderToStaticMarkup 冒烟）')
console.log('='.repeat(78))
// 说明：静态渲染下 useEffect 不执行，所以页面停在 Loading 骨架态是正常的；
// 这里只验证组件树能跑完、标题与骨架都出来了，不验证数据加载。
const { React, MemoryRouter, MyExams, MyLearning, renderToStaticMarkup } = ex
const h = React.createElement
for (const [name, Comp, expectText] of [
  ['我的考试 MyExams', MyExams, '我的考试'],
  ['我的学习 MyLearning', MyLearning, '我的学习'],
]) {
  try {
    const html = renderToStaticMarkup(h(MemoryRouter, { initialEntries: ['/'] }, h(Comp, {})))
    const text = html.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim()
    const hasTitle = text.includes(expectText)
    const hasSkeleton = html.includes('skel')
    const ok = hasTitle && hasSkeleton
    if (ok) pass++
    else fail++
    console.log(
      `  ${ok ? '✅' : '❌'} ${name.padEnd(26)} ${String(html.length).padStart(6)} 字符  标题:${hasTitle ? '有' : '无'} 骨架:${hasSkeleton ? '有' : '无'}  「${text.slice(0, 40)}」`
    )
  } catch (e) {
    fail++
    console.log(`  ❌ ${name.padEnd(26)} 抛错：${String(e.message).slice(0, 70)}`)
  }
}

console.log()
console.log('='.repeat(78))
console.log(`${pass}/${pass + fail} 通过${fail ? `，${fail} 项失败` : ''}`)
console.log('='.repeat(78))
process.exit(fail === 0 ? 0 : 1)
