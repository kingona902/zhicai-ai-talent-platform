/**
 * 在 Node 里执行 bundle.js，模拟浏览器环境，抓出真实运行时报错。
 * 目的：定位「页面全白」的根因（大概率是某个模块在顶层抛错）。
 */
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const code = fs.readFileSync(path.join(dist, 'bundle.js'), 'utf8')

// 最小浏览器环境
const listeners = {}
const makeEl = () => ({
  style: {}, dataset: {}, children: [], classList: { add() {}, remove() {}, contains: () => false },
  setAttribute() {}, getAttribute: () => null, appendChild(c) { this.children.push(c); return c },
  removeChild() {}, insertBefore(c) { this.children.push(c); return c }, remove() {},
  addEventListener() {}, removeEventListener() {}, dispatchEvent() {}, focus() {}, blur() {},
  getBoundingClientRect: () => ({ width: 0, height: 0, top: 0, left: 0, right: 0, bottom: 0 }),
  querySelector: () => null, querySelectorAll: () => [],
  cloneNode() { return makeEl() }, contains: () => false,
  offsetWidth: 0, offsetHeight: 0, clientWidth: 0, clientHeight: 0,
  scrollWidth: 0, scrollHeight: 0, parentNode: null, firstChild: null, lastChild: null,
  textContent: '', innerHTML: '', tagName: 'DIV',
})

const root$ = makeEl()
const document$ = {
  createElement: makeEl, createElementNS: makeEl, createTextNode: () => ({}),
  getElementById: (id) => (id === 'root' ? root$ : null),
  querySelector: () => null, querySelectorAll: () => [],
  addEventListener() {}, removeEventListener() {}, dispatchEvent() {},
  documentElement: makeEl(), head: makeEl(), body: makeEl(),
  createTreeWalker: () => ({ nextNode: () => null }),
  visibilityState: 'visible', hidden: false, readyState: 'complete',
}

const sandbox = {
  console,
  document: document$,
  navigator: { userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64) Chrome/120', language: 'zh-CN', platform: 'Win32', clipboard: {} },
  location: { href: 'http://127.0.0.1:5180/', origin: 'http://127.0.0.1:5180', pathname: '/', search: '', hash: '' },
  history: { pushState() {}, replaceState() {}, back() {}, forward() {} },
  localStorage: { _d: new Map(), getItem(k) { return this._d.has(k) ? this._d.get(k) : null }, setItem(k, v) { this._d.set(k, String(v)) }, removeItem(k) { this._d.delete(k) }, clear() { this._d.clear() } },
  sessionStorage: { _d: new Map(), getItem(k) { return this._d.has(k) ? this._d.get(k) : null }, setItem(k, v) { this._d.set(k, String(v)) }, removeItem() {} },
  window: null,
  self: null,
  matchMedia: () => ({ matches: false, media: '', addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
  requestAnimationFrame: (cb) => setTimeout(() => cb(Date.now()), 16),
  cancelAnimationFrame: (id) => clearTimeout(id),
  setTimeout, clearTimeout, setInterval, clearInterval,
  performance: { now: () => Date.now(), mark() {}, measure() {} },
  ResizeObserver: class { observe() {} unobserve() {} disconnect() {} },
  IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} takeRecords() { return [] } },
  MutationObserver: class { observe() {} disconnect() {} takeRecords() { return [] } },
  getComputedStyle: () => new Proxy({}, { get: () => '' }),
  CustomEvent: class { constructor(t, o) { this.type = t; this.detail = o?.detail } },
  Event: class { constructor(t) { this.type = t } preventDefault() {} stopPropagation() {} },
  DOMParser: class { parseFromString() { return document$ } },
  fetch: async (url, opts) => {
    const u = String(url)
    if (u.startsWith('/api')) {
      return {
        ok: true, status: 200, headers: { get: () => 'application/json' },
        text: async () => JSON.stringify({ code: 0, message: 'ok', data: null }),
        json: async () => ({ code: 0, message: 'ok', data: null }),
      }
    }
    return { ok: true, status: 200, text: async () => '', json: async () => ({}) }
  },
  URL, URLSearchParams, TextEncoder, TextDecoder, Headers, Request, Response,
  AbortController, Blob, FormData, atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  structuredClone: (v) => JSON.parse(JSON.stringify(v)),
  queueMicrotask,
}
sandbox.window = sandbox
sandbox.self = sandbox
sandbox.globalThis = sandbox

const ctx = vm.createContext(sandbox)

console.log('执行 bundle.js …')
try {
  const wrapped = code.replace(/^export\s*\{[^}]*\};?\s*$/m, '')  // 去掉 ESM 导出（vm 里无意义）
  vm.runInContext(wrapped, ctx, { filename: 'bundle.js', timeout: 20000 })
  console.log('\n✅ bundle.js 执行完成（无顶层异常）')
  console.log('   root 子节点数：', root$.children.length)
} catch (e) {
  console.log('\n❌ bundle.js 执行抛错：')
  console.log('   ' + (e && e.message))
  console.log('\n堆栈（前 12 行）：')
  console.log(String(e && e.stack).split('\n').slice(0, 12).join('\n'))
  process.exitCode = 1
}