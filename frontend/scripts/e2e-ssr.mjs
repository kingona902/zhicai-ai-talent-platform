/**
 * 直接验证 App 组件的渲染逻辑（不依赖 React 调度器）。
 *
 * 思路：用 react-dom/server 的 renderToStaticMarkup 在 Node 里渲染
 * <MemoryRouter><App/></MemoryRouter>，这会真实执行 App 的组件树，
 * 走完 Bootstrap → Routes → Login 的完整逻辑。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const bundle = fs.readFileSync(path.join(dist, 'bundle.js'), 'utf8')

// jsdom 环境（ReactDOM 需要 document）
const { JSDOM } = await import('jsdom')
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
  url: 'http://127.0.0.1:5180/',
  pretendToBeVisual: true,
})
globalThis.window = dom.window
globalThis.document = dom.window.document
try { Object.defineProperty(globalThis, 'navigator', { configurable: true, value: dom.window.navigator }) } catch {}
globalThis.localStorage = dom.window.localStorage
globalThis.location = dom.window.location
globalThis.history = dom.window.history
globalThis.HTMLElement = dom.window.HTMLElement
globalThis.Element = dom.window.Element
globalThis.Node = dom.window.Node
globalThis.MutationObserver = dom.window.MutationObserver
globalThis.getComputedStyle = dom.window.getComputedStyle
globalThis.requestAnimationFrame = (cb) => setTimeout(() => cb(Date.now()), 16)
globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
globalThis.IS_REACT_ACT_ENVIRONMENT = true

// 把 bundle 里的 React / ReactDOM / Router 暴露出来供测试使用
const mod = await import('node:module')
const patched = bundle + `
;globalThis.__exported = { React, ReactDOM, ReactDOMServer, MemoryRouter, App, useAuth, BrowserRouter };
`
try {
  const fn = new Function('globalThis', 'window', 'document', 'navigator', 'localStorage', 'location', 'history',
    'HTMLElement', 'Element', 'Node', 'MutationObserver', 'getComputedStyle', 'requestAnimationFrame',
    'ResizeObserver', patched)
  fn(globalThis, dom.window, dom.window.document, dom.window.navigator, dom.window.localStorage,
    dom.window.location, dom.window.history, dom.window.HTMLElement, dom.window.Element,
    dom.window.Node, dom.window.MutationObserver, dom.window.getComputedStyle,
    globalThis.requestAnimationFrame, globalThis.ResizeObserver)
} catch (e) {
  console.log('加载 bundle 失败：', e.message)
  process.exit(1)
}

const ex = globalThis.__exported
console.log('导出检查：', Object.keys(ex).filter((k) => ex[k]).join(', ') || '(空)')

if (!ex.ReactDOMServer || !ex.App || !ex.MemoryRouter) {
  console.log('\n⚠️ bundle 未暴露 renderToStaticMarkup / App / MemoryRouter，无法服务端渲染验证。')
  console.log('   改用 createRoot + flushSync 方式。')

  const { createRoot } = ex.ReactDOM
  const { act } = { act: null }
  const container = dom.window.document.getElementById('root')
  const root2 = createRoot(container)
  const React = ex.React
  const { MemoryRouter } = ex

  root2.render(
    React.createElement(MemoryRouter, { initialEntries: ['/'] },
      React.createElement(ex.App, {})),
  )

  // 同步 flush 若干次，让 effect 链跑完
  await new Promise((r) => setTimeout(r, 800))
  const text = container.textContent.replace(/\s+/g, ' ').trim()
  console.log('\n渲染后可见文本长度：', text.length)
  console.log('前 300 字：', text.slice(0, 300) || '(空)')
  console.log('\n' + (text.length > 10 ? '✅ 渲染成功' : '❌ 仍然空白'))
  process.exit(text.length > 10 ? 0 : 1)
} else {
  const { renderToStaticMarkup } = ex.ReactDOMServer
  const { MemoryRouter } = ex
  const React = ex.React
  const html = renderToStaticMarkup(
    React.createElement(MemoryRouter, { initialEntries: ['/'] }, React.createElement(ex.App, {})),
  )
  console.log('\nSSR 输出长度：', html.length)
  console.log(html.slice(0, 600))
  console.log('\n' + (html.length > 100 ? '✅ App 渲染成功' : '❌ 输出过短'))
  process.exit(html.length > 100 ? 0 : 1)
}