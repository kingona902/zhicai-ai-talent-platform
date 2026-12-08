/**
 * 模拟浏览器加载完整流程，检查每一跳是否都 200 OK。
 * 不解析 React（避免 hooks 警告），只看资源链是否完整。
 */
const BASE = 'http://127.0.0.1:5180'

async function check(p) {
  try {
    const r = await fetch(BASE + p)
    return { p, status: r.status, bytes: (await r.text()).length }
  } catch (e) {
    return { p, status: 'ERR', err: e.message }
  }
}

const checks = [
  '/',
  '/dist/main.js',
  '/dist/App.js',
  '/dist/components/Shell.js',
  '/dist/components/Chart.js',
  '/dist/components/ui.js',
  '/dist/components/icons.js',
  '/dist/api/client.js',
  '/dist/api/service.js',
  '/dist/api/modules.js',
  '/dist/store/auth.js',
  '/dist/types/index.js',
  '/dist/styles/app.css',
  '/dist/styles/tokens.css',
  '/dist/pages/Login.js',
  '/dist/pages/Dashboard.js',
  // 后端 API：检查代理是否需要前端 → 后端
  // 前端访问后端是通过 :5180 → :8000 吗？看 serve-browser.mjs 是否有 /api 代理
]

const results = await Promise.all(checks.map(check))
const fail = results.filter(r => r.status !== 200)
console.log(`OK ${results.length - fail.length}/${results.length}`)
console.log('失败项：')
fail.forEach(f => console.log(`  ${f.status} ${f.p} ${f.err || ''}`))

// 关键：检查后端是否可达
try {
  const backend = await fetch('http://127.0.0.1:8000/api/v1/ops/system')
  console.log('\n后端独立可达：' + backend.status)
} catch (e) {
  console.log('\n后端不可达：' + e.message)
}

// 关键：检查前端代理是否将 /api 转到 :8000
try {
  const proxied = await fetch(BASE + '/api/v1/ops/system')
  console.log('前端代理 /api 状态：' + proxied.status)
} catch (e) {
  console.log('前端代理 /api 失败：' + e.message)
}