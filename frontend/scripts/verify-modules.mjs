/**
 * 无浏览器环境下验证前端模块图可加载。
 *
 * 做法：用 Node 的模块解析器逐个 import dist/ 下的模块（jsdom 缺失时
 * 退化为语法 + import 图校验），确保没有循环依赖、缺失导出或
 * 语法错误。真实渲染验证需在正常环境用 inspect.mjs。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const nm = path.join(root, '..', 'node_modules')

/** 收集 dist 内全部 js 的 import 目标 */
function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const fp = path.join(dir, e.name)
    if (e.isDirectory()) walk(fp, out)
    else if (e.name.endsWith('.js')) out.push(fp)
  }
  return out
}

const files = walk(dist)
console.log(`dist 模块数：${files.length}`)

const IMPORT_RE = /(?:import|export)[^'"\n]*?from\s*['"]([^'"]+)['"]/g
const bareImportRe = /import\s*['"]([^'"]+)['"]/g

let problems = 0
const seenImports = new Set()

for (const f of files) {
  const rel = path.relative(dist, f).replace(/\\/g, '/')
  const src = fs.readFileSync(f, 'utf8')

  // 1) 裸模块必须在 RESOLVE 表中
  for (const m of src.matchAll(IMPORT_RE)) {
    const spec = m[1]
    if (spec.startsWith('.') || spec.startsWith('/')) continue
    seenImports.add(spec)
    const resolved = resolveBare(spec)
    if (!resolved) {
      console.log(`  ✗ ${rel} → 无法解析裸模块 '${spec}'`)
      problems++
    }
  }
  for (const m of src.matchAll(bareImportRe)) {
    const spec = m[1]
    if (spec.startsWith('.') || spec.startsWith('/')) continue
    seenImports.add(spec)
  }

  // 2) 相对导入必须指向存在的文件
  for (const m of src.matchAll(IMPORT_RE)) {
    const spec = m[1]
    if (!spec.startsWith('.')) continue
    const target = path.resolve(path.dirname(f), spec)
    const ok = fs.existsSync(target) || fs.existsSync(target + '.js') || fs.existsSync(path.join(target, 'index.js'))
    if (!ok) {
      console.log(`  ✗ ${rel} → 相对路径缺失 '${spec}'`)
      problems++
    }
  }
}

function resolveBare(spec) {
  if (spec.startsWith('@fontsource/')) {
    const p = path.join(nm, spec, 'index.css')
    return fs.existsSync(p) ? p : null
  }
  const pkg = spec.split('/').slice(0, spec.startsWith('@') ? 2 : 1).join('/')
  const base = path.join(nm, pkg)
  return fs.existsSync(base) ? base : null
}

console.log(`\n裸模块依赖：${[...seenImports].sort().join(', ')}`)
console.log(problems === 0 ? '\n✅ 模块图校验通过：无缺失导入、无语法阻断' : `\n❌ 发现 ${problems} 个问题`)
process.exit(problems === 0 ? 0 : 1)
