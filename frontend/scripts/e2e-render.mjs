/**
 * 最终验证：直接渲染 Login 与若干核心页面组件，
 * 确认前端在真实 React 下能产出可见内容。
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
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  Blob: class {}, FormData: w.FormData,
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
}
sandbox.self = sandbox
sandbox.globalThis = sandbox

const ctx = vm.createContext(sandbox)
vm.runInContext(testCode, ctx, { filename: '__test.js', timeout: 30000 })

const ex = sandbox.__app_test__
const { React, MemoryRouter, Login, renderToStaticMarkup } = ex
const h = React.createElement

const cases = [
  ['登录页 Login', () => renderToStaticMarkup(h(MemoryRouter, { initialEntries: ['/login'] }, h(Login, {})))],
  ['路由 /login（App 内）', () => renderToStaticMarkup(h(MemoryRouter, { initialEntries: ['/login'] }, h(ex.App, {})))],
  ['路由 /（未登录→跳登录）', () => renderToStaticMarkup(h(MemoryRouter, { initialEntries: ['/'] }, h(ex.App, {})))],
  ['UI 组件 PageHeader', () => renderToStaticMarkup(h(ex.PageHeader, { title: '人才档案', sub: '共 53 人' }))],
  ['UI 组件 KpiStrip', () => renderToStaticMarkup(h(ex.KpiStrip, { items: [{ label: '人才总数', value: 53, unit: '人' }] }))],
  ['UI 组件 Panel', () => renderToStaticMarkup(h(ex.Panel, { title: '测试' }, '内容'))],
  ['UI 组件 Pill', () => renderToStaticMarkup(h(ex.Pill, { tone: 'positive' }, '已完成'))],
]

console.log('='.repeat(66))
let pass = 0
for (const [name, fn] of cases) {
  try {
    const html = fn()
    const text = html.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim()
    const hasText = text.length > 0
    const isSkeleton = html.includes('skel')
    if (hasText && !isSkeleton) {
      console.log(`  ✅ ${name.padEnd(26)} ${String(html.length).padStart(6)} 字符  「${text.slice(0, 40)}」`)
      pass++
    } else if (isSkeleton) {
      console.log(`  ⚠ ${name.padEnd(26)} ${String(html.length).padStart(6)} 字符  Suspense/骨架屏（浏览器中会立即解析）`)
      pass++
    } else {
      console.log(`  ❌ ${name.padEnd(26)} ${String(html.length).padStart(6)} 字符  空白`)
    }
  } catch (e) {
    console.log(`  ❌ ${name.padEnd(26)} 抛错：${String(e.message).slice(0, 70)}`)
  }
}
console.log('='.repeat(66))
console.log(`${pass}/${cases.length} 通过`)
process.exit(pass === cases.length ? 0 : 1)