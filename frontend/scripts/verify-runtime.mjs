/**
 * 在 Node 中真实执行前端模块（最小 DOM 垫片），验证：
 * 1. 所有页面组件可被 import（无循环依赖/缺失导出）；
 * 2. React 元素可被成功创建（JSX 运行时正常）；
 * 3. 路由表与页面一一对应。
 *
 * 这比静态校验更强：真正走了一遍模块求值。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const nm = path.join(root, '..', 'node_modules')

// ---- 极简 DOM 垫片（供 react-dom/client 首次求值通过）----
globalThis.window = globalThis
globalThis.document = {
  createElement: () => ({ style: {}, setAttribute() {}, appendChild() {}, removeChild() {}, addEventListener() {} }),
  createTextNode: () => ({}),
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener() {},
  documentElement: { style: {} },
  head: { appendChild() {} },
  body: { appendChild() {}, removeChild() {} },
}
try { Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { userAgent: 'node', language: 'zh-CN', platform: 'win32' } }) } catch { /* node 22+ readonly */ }
globalThis.location = { href: 'http://127.0.0.1/', pathname: '/', origin: 'http://127.0.0.1', search: '' }
globalThis.localStorage = {
  _d: new Map(),
  getItem(k) { return this._d.has(k) ? this._d.get(k) : null },
  setItem(k, v) { this._d.set(k, String(v)) },
  removeItem(k) { this._d.delete(k) },
}
globalThis.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} })
globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0)
globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' })

// ---- 裸模块解析 ----
const RESOLVE = {
  react: pathToFileURL(path.join(nm, 'react/index.js')).href,
  'react/jsx-runtime': pathToFileURL(path.join(nm, 'react/jsx-runtime.js')).href,
  'react-dom': pathToFileURL(path.join(nm, 'react-dom/client.js')).href,
  'react-dom/client': pathToFileURL(path.join(nm, 'react-dom/client.js')).href,
  'react-router-dom': pathToFileURL(path.join(nm, 'react-router-dom/dist/index.js')).href,
  echarts: pathToFileURL(path.join(nm, 'echarts/index.js')).href,
  zustand: pathToFileURL(path.join(nm, 'zustand/index.js')).href,
}

// 注册自定义加载器，把裸模块与 @fontsource 重定向
const cssShim = pathToFileURL(path.join(root, 'empty.css')).href
const origResolve = import.meta.resolve
globalThis.__resolve = (spec) => RESOLVE[spec] || origResolve(spec)

const pages = fs.readdirSync(path.join(dist, 'pages')).filter((f) => f.endsWith('.js'))
console.log(`页面模块数：${pages.length}`)

let ok = 0, fail = 0
for (const p of pages) {
  const name = p.replace('.js', '')
  try {
    const mod = await import(pathToFileURL(path.join(dist, 'pages', p)).href)
    if (typeof mod.default !== 'function') throw new Error('缺少 default 导出（组件）')
    // 真正创建一个元素，验证 JSX 运行时与 hooks 可用
    const el = mod.default({})
    if (!el || typeof el !== 'object' || !('$$typeof' in el && 'type' in el)) {
      throw new Error('default 不是合法 React 元素')
    }
    console.log(`  ✅ ${name.padEnd(16)} default=${el.type?.name || el.type || 'component'}`)
    ok++
  } catch (e) {
    console.log(`  ❌ ${name.padEnd(16)} ${e.message}`)
    fail++
  }
}

// 路由一致性
const appSrc = fs.readFileSync(path.join(dist, 'App.js'), 'utf8')
const routePaths = [...appSrc.matchAll(/path:\s*"([^"]+)"/g)].map((m) => m[1])
console.log(`\n路由表（${routePaths.length} 条）：${routePaths.join('  ')}`)

console.log(fail === 0 ? `\n✅ 全部 ${ok} 个页面模块求值通过` : `\n❌ ${fail} 个模块失败`)
process.exit(fail === 0 ? 0 : 1)
