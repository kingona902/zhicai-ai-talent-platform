/**
 * 本环境专用的静态预览服务器（配合 scripts/build.mjs 产出的 bundle）。
 *
 * 为什么不直接用 vite dev：
 *   本沙箱禁止子进程使用管道 stdio，Vite 启动所需的 esbuild service
 *   进程会被拒绝（EPERM）。因此改用 Rollup 打包（纯进程内）+
 *   本静态服务器伺服。
 *
 * 特性：
 *   - 伺服 dist/bundle.js、dist/bundle.css、dist/index.html
 *   - /api/* 反向代理到后端 127.0.0.1:8000
 *   - SPA 回退：非 /api、非静态文件的路径一律返回 index.html
 */
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const PORT = 5180
const BACKEND_PORT = 8000

const MIME = {
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2',
  '.woff': 'font/woff',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.html': 'text/html; charset=utf-8',
}

function send(res, status, body, type = 'text/plain; charset=utf-8') {
  res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' })
  res.end(body)
}

function serveFile(fp, res) {
  // 目录穿越防护：解析后的绝对路径必须仍在 dist 目录内
  const safe = path.resolve(dist, fp)
  if (!safe.startsWith(dist + path.sep) && safe !== dist) return false
  if (!fs.existsSync(safe) || !fs.statSync(safe).isFile()) return false
  const ext = path.extname(safe)
  res.writeHead(200, {
    'Content-Type': MIME[ext] || 'application/octet-stream',
    'Cache-Control': 'no-store',
  })
  fs.createReadStream(safe).pipe(res)
  return true
}

/** 反向代理 /api → 后端 */
function proxy(req, res) {
  const opts = {
    hostname: '127.0.0.1',
    port: BACKEND_PORT,
    path: req.url,
    method: req.method,
    headers: { ...req.headers, host: `127.0.0.1:${BACKEND_PORT}` },
  }
  const p = http.request(opts, (prx) => {
    res.writeHead(prx.statusCode || 502, prx.headers)
    prx.pipe(res)
  })
  p.on('error', (e) => {
    send(res, 502, JSON.stringify({
      code: 502,
      message: `后端服务未启动（127.0.0.1:${BACKEND_PORT}）：${e.message}`,
    }), 'application/json; charset=utf-8')
  })
  req.pipe(p)
}

const server = http.createServer((req, res) => {
  // decodeURIComponent 对非法百分号编码会抛 URIError，未捕获会让进程退出（单请求 DoS）
  let pathname
  try {
    pathname = decodeURIComponent(new URL(req.url, `http://127.0.0.1:${PORT}`).pathname)
  } catch {
    send(res, 400, 'Bad Request')
    return
  }

  // 1) API 代理
  if (pathname.startsWith('/api/')) {
    proxy(req, res)
    return
  }

  // 2) 静态文件（带扩展名或已存在）
  const rel = pathname === '/' ? '/index.html' : pathname
  const fp = path.join(dist, rel.replace(/^\/+/, ''))
  if (serveFile(fp, res)) return

  // 3) SPA 回退
  if (serveFile(path.join(dist, 'index.html'), res)) return

  send(res, 404, `404 ${pathname}`)
})

server.listen(PORT, '127.0.0.1', () => {
  const hasBundle = fs.existsSync(path.join(dist, 'bundle.js'))
  console.log(`智才 · AI 数字化人才平台 —— 前端预览`)
  console.log(`  地址：http://127.0.0.1:${PORT}/`)
  console.log(`  产物：${dist}`)
  console.log(`  bundle：${hasBundle ? '已就绪 ✓' : '缺失 ✗ 请先运行 node scripts/build.mjs'}`)
  console.log(`  API 代理：/api → http://127.0.0.1:${BACKEND_PORT}`)
  console.log('\n  按 Ctrl+C 停止')
})