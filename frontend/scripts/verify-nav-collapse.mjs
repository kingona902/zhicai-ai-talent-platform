/**
 * 可折叠分组（人才管理对超管吸附收纳）专项验证。
 *
 * 覆盖：配置判定、默认收起、手动切换、localStorage 记忆、跨刷新持久化、
 * 当前页自动展开、其他角色不受影响、真实挂载后的 DOM 结构。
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

function makeSandbox() {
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
  return sandbox.__app_test__
}

let ex = makeSandbox()
let pass = 0
let fail = 0
const check = (name, actual, expected) => {
  const ok = String(actual) === String(expected)
  if (ok) pass++
  else fail++
  console.log(`  ${ok ? '✅' : '❌'} ${name.padEnd(50)} 期望 ${String(expected).padEnd(7)} 实际 ${actual}`)
}
const checkTrue = (name, cond, detail = '') => {
  if (cond) pass++
  else fail++
  console.log(`  ${cond ? '✅' : '❌'} ${name}${detail ? '  ' + detail : ''}`)
}

const talentGroupOf = (ex) => ex.NAV_GROUPS.find((g) => g.label === '人才管理')

// ============ 一、配置判定 ============
console.log('='.repeat(76))
console.log('一、可折叠配置')
console.log('='.repeat(76))

const talentGroup = talentGroupOf(ex)
check('「人才管理」配置了 collapsibleFor', Array.isArray(talentGroup.collapsibleFor), true)
check('collapsibleFor 仅含 admin', talentGroup.collapsibleFor.join(','), 'admin')

for (const [role, expected] of [['admin', true], ['hr', false], ['manager', false], ['employee', false]]) {
  check(`isCollapsible(人才管理, ${role})`, ex.isCollapsible(talentGroup, role), expected)
}
// 其他组不该被折叠
for (const label of ['概览', '系统', 'AI 能力']) {
  const g = ex.NAV_GROUPS.find((x) => x.label === label)
  check(`isCollapsible(${label}, admin)`, ex.isCollapsible(g, 'admin'), false)
}

// ============ 二、默认收起 + 切换 + 记忆 ============
console.log()
console.log('='.repeat(76))
console.log('二、默认收起 / 手动切换 / localStorage 记忆')
console.log('='.repeat(76))

ex.resetCollapseMemory()
check('清空记忆后：超管默认收起', ex.isGroupCollapsed(talentGroup, 'admin'), true)
check('清空记忆后：hr 不可折叠 → 不算收起', ex.isGroupCollapsed(talentGroup, 'hr'), false)

// 手动展开
const afterToggle = ex.toggleGroupCollapsed(talentGroup, 'admin')
check('切一次 → 展开', afterToggle, false)
check('展开后 isGroupCollapsed', ex.isGroupCollapsed(talentGroup, 'admin'), false)

// 模拟刷新：重建整个沙箱（localStorage 是 jsdom 的，跨沙箱共享）
ex = makeSandbox()
const refreshedGroup = talentGroupOf(ex)
check('刷新后仍记得「展开」', ex.isGroupCollapsed(refreshedGroup, 'admin'), false)

// 再切回收起，再刷新验证
ex.toggleGroupCollapsed(refreshedGroup, 'admin')
ex = makeSandbox()
check('再切回收起 + 刷新后仍记得「收起」', ex.isGroupCollapsed(talentGroupOf(ex), 'admin'), true)

// 非可折叠角色调用 toggle 应无效
const beforeRaw = w.localStorage.getItem('nav.collapsed.v1')
const hrToggle = ex.toggleGroupCollapsed(talentGroupOf(ex), 'hr')
check('hr 调用 toggle 返回 false（不可折叠）', hrToggle, false)
check('hr 调用 toggle 不写入存储', w.localStorage.getItem('nav.collapsed.v1'), beforeRaw)
check('hr 的 isGroupCollapsed 恒为 false', ex.isGroupCollapsed(talentGroupOf(ex), 'hr'), false)

// ============ 三、真实挂载 DOM 结构 ============
console.log()
console.log('='.repeat(76))
console.log('三、真实挂载（createRoot）')
console.log('='.repeat(76))

ex.resetCollapseMemory()
const { React, MemoryRouter, Shell, useAuth, createRoot, NAV_GROUPS } = ex
const h = React.createElement

const USERS = {
  admin: { id: 1, username: 'admin', name: '系统管理员', role: 'admin', role_name: '系统管理员', perms: ['*'] },
  hr: { id: 2, username: 'hr', name: '王秀英', role: 'hr', role_name: 'HR 专员',
    perms: ['talent:read', 'talent:write', 'talent:pool_read', 'talent:manage', 'assess:read', 'assess:manage',
      'match:read', 'match:manage', 'train:read', 'train:manage', 'kb:read', 'kb:manage', 'ai:use',
      'data:query', 'report:read', 'report:export', 'org:read', 'org:manage', 'system:log'] },
}

async function mountShell(role, pathname = '/') {
  useAuth.setState({ user: USERS[role], token: 'fake-token', loading: false })
  const container = w.document.getElementById('root')
  container.innerHTML = ''
  const rootObj = createRoot(container)
  rootObj.render(h(MemoryRouter, { initialEntries: [pathname] }, h(Shell, null, h('div', null, '内容'))))
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 25))
    if (container.innerHTML.length > 500) break
  }
  const html = container.innerHTML
  rootObj.unmount()
  return html
}

// 超管默认收起：应出现折叠按钮，且不含人才管理子项
const adminHtml = await mountShell('admin')
console.log(`  admin 渲染长度：${adminHtml.length}`)
checkTrue('超管：出现折叠按钮 nav__group-toggle', adminHtml.includes('nav__group-toggle'))
checkTrue('超管：折叠按钮 aria-expanded=false', adminHtml.includes('aria-expanded="false"'))
checkTrue('超管：默认收起 → 不含「人才档案」', !adminHtml.includes('人才档案'))
checkTrue('超管：默认收起 → 不含「岗位匹配」', !adminHtml.includes('岗位匹配'))
checkTrue('超管：其他组正常展开（含「运维与日志」）', adminHtml.includes('运维与日志'))
checkTrue('超管：仍保留「人才管理」标题', adminHtml.includes('人才管理'))

// hr 不受影响：常驻展开
const hrHtml = await mountShell('hr')
checkTrue('hr：无折叠按钮', !hrHtml.includes('nav__group-toggle'))
checkTrue('hr：「人才档案」正常显示', hrHtml.includes('人才档案'))
checkTrue('hr：「岗位匹配」正常显示', hrHtml.includes('岗位匹配'))

// 展开后（写 localStorage 再挂载）应出现子项
ex.toggleGroupCollapsed(talentGroupOf(ex), 'admin')
const adminExpanded = await mountShell('admin')
checkTrue('超管展开后：出现「人才档案」', adminExpanded.includes('人才档案'))
checkTrue('超管展开后：aria-expanded=true', adminExpanded.includes('aria-expanded="true"'))

// 当前页在收起组内 → 自动展开（不改存储）
ex.resetCollapseMemory()
check('（前置）重置后为收起', ex.isGroupCollapsed(talentGroupOf(ex), 'admin'), true)
const onTalentPage = await mountShell('admin', '/talents')
checkTrue('超管在 /talents 时：该组自动展开显示子项', onTalentPage.includes('人才档案'))
checkTrue('自动展开不写入存储（仍为默认收起）', w.localStorage.getItem('nav.collapsed.v1') === null)

console.log()
console.log('='.repeat(76))
console.log(`${pass}/${pass + fail} 通过${fail ? `，${fail} 项失败` : ''}`)
console.log('='.repeat(76))
process.exit(fail === 0 ? 0 : 1)
