/**
 * 把 tsc 发射的 dist/ 目录修补成浏览器可直接加载的产物。
 *
 * tsc 发射的两个问题（导致 `dist/main.js` 第一跳 404 + 页面无样式）：
 *   1) 无扩展名相对 import（'./App'）—— 浏览器和静态服务器需要 './App.js'
 *   2) CSS 文件没被拷贝到 dist/ —— TS 编译器只处理 .ts/.tsx
 *
 * 本脚本只做最小修补，不引入打包器依赖：
 *   - 遍历 dist/ 所有 .js，把 from './App' / '../api/modules' 改为 './App.js'
 *   - 把 import('./pages/Login') 这类动态 import 也补全
 *   - 从 src/styles/ 复制所有 .css 到 dist/styles/
 *
 * 重新跑 `tsc` 之后必须再跑一次（脚本幂等：已带 .js 的不会再被改）。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const srcStyles = path.join(root, '..', 'src', 'styles')

const jsExt = /\.m?js$/i

function* walkJs(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const fp = path.join(dir, e.name)
    if (e.isDirectory()) yield* walkJs(fp)
    else if (jsExt.test(e.name)) yield fp
  }
}

const REL_FROM = /(from\s*['"])(\.{1,2}\/[^'"\\]+)(['"])/g
const REL_DYN = /(import\s*\(\s*['"])(\.{1,2}\/[^'"\\]+)(['"]\s*\))/g

let patched = 0
for (const fp of walkJs(dist)) {
  const base = path.dirname(fp)
  let src = fs.readFileSync(fp, 'utf8')
  let dirty = false

  const fix = (m, p1, spec, p2) => {
    if (/\.[a-z0-9]{1,5}$/i.test(spec)) return m
    const abs = path.resolve(base, spec.replace(/\//g, path.sep))
    const candidates = [abs, abs + '.js', abs + '.mjs', abs + '.json']
    for (const c of candidates) {
      if (fs.existsSync(c)) {
        dirty = true
        return `${p1}${spec}${c.slice(abs.length)}${p2}`
      }
    }
    dirty = true
    return `${p1}${spec}.js${p2}`
  }

  src = src.replace(REL_FROM, fix)
  src = src.replace(REL_DYN, fix)

  if (dirty) {
    fs.writeFileSync(fp, src, 'utf8')
    patched++
  }
}
console.log(`✓ 已为 ${patched} 个 JS 补全相对 import 扩展名`)

// 复制 CSS
const targetCssDir = path.join(dist, 'styles')
fs.mkdirSync(targetCssDir, { recursive: true })
let cssCopied = 0
for (const f of fs.readdirSync(srcStyles)) {
  if (f.endsWith('.css')) {
    fs.copyFileSync(path.join(srcStyles, f), path.join(targetCssDir, f))
    cssCopied++
  }
}
console.log(`✓ 已复制 ${cssCopied} 个 CSS 到 dist/styles/`)

console.log('\n提示：真实交付请用 vite build 重新生成（已在 vite.config.mjs 配好）。')
console.log('此脚本仅为本沙箱内浏览器验证提供最小可加载补丁。')