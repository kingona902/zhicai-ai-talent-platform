/**
 * 用 Rollup 打包前端（纯 JS + 原生 NAPI，不 spawn 子进程，可绕过沙箱）。
 *
 * 为什么不用 vite/esbuild：
 *   - esbuild 的 JS API 内部仍会 spawn 一个 service 进程（管道 stdio），
 *     本沙箱拒绝（EPERM）；
 *   - Vite 启动时同样要 spawn esbuild。
 *   Rollup 用 @rollup/rollup-win32-x64-msvc 的原生绑定，纯进程内执行。
 *
 * 依赖解析：node 风格的 import 解析由 @rollup/plugin-node-resolve 提供，
 * 若未安装则用内置的最小解析器（只处理裸包名 + 相对路径）。
 *
 * 产物：dist/bundle.js（单文件 ESM，CSS 以注入方式内联）。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = path.dirname(fileURLToPath(import.meta.url))
const dist = path.join(root, '..', 'dist')
const src = path.join(root, '..', 'src')
const nm = path.join(root, '..', 'node_modules')

const { rollup } = await import('rollup')
const commonjs = (await import('@rollup/plugin-commonjs')).default
const nodeResolve = (await import('@rollup/plugin-node-resolve')).nodeResolve

/**
 * React / react-dom / zustand 等生产包里残留：
 *   - `import.meta.env.MODE`（@rollup/plugin-commonjs 转译 process.env 的副产物）
 *   - `process.env.NODE_ENV`（若 commonjs 未完全处理）
 *
 * 两者在浏览器中都会抛 ReferenceError/SyntaxError，导致整个 bundle 无法执行
 * （表现为页面白屏）。这里在 renderChunk 阶段（最终产物上）统一替换为常量。
 */
const replaceEnv = {
  name: 'replace-env',
  renderChunk(code) {
    if (!code.includes('import.meta') && !code.includes('process.env')) return null
    const out = code
      .replace(/import\.meta\.env\s*\?\s*import\.meta\.env\.MODE\s*:\s*void 0/g, '"production"')
      .replace(/import\.meta\.env\.MODE/g, '"production"')
      .replace(/import\.meta\.env/g, '({})')
      .replace(/import\.meta/g, '({ url: location.href })')
      .replace(/process\.env\.NODE_ENV/g, '"production"')
      .replace(/process\.env/g, '({})')
    return { code: out, map: null }
  },
}

// ---------- 依赖解析插件 ----------
// 通用解析：读取包的 package.json，按 exports/module/main 找入口
function readPkg(pkgName) {
  const dir = path.join(nm, pkgName)
  const pj = path.join(dir, 'package.json')
  if (!fs.existsSync(pj)) return null
  try {
    return JSON.parse(fs.readFileSync(pj, 'utf8'))
  } catch {
    return null
  }
}

/** 在 exports 字段里按子路径/条件找文件 */
function pickExport(pkg, sub) {
  const exp = pkg.exports
  if (!exp) return null
  const key = sub ? './' + sub : '.'
  const cond = ['browser', 'import', 'module', 'default']

  const walk = (node) => {
    if (typeof node === 'string') return node
    if (!node || typeof node !== 'object') return null
    // 先按条件顺序找
    for (const c of cond) {
      if (node[c] !== undefined) {
        const r = walk(node[c])
        if (r) return r
      }
    }
    for (const v of Object.values(node)) {
      const r = walk(v)
      if (r) return r
    }
    return null
  }

  if (typeof exp === 'string') return sub ? null : exp
  if (Object.prototype.hasOwnProperty.call(exp, key)) {
    const r = walk(exp[key])
    if (r) return r
  }
  // 通配兜底
  for (const [k, v] of Object.entries(exp)) {
    if (!k.includes('*')) continue
    const [pre, post] = k.split('*')
    if (sub && sub.startsWith(pre) && sub.endsWith(post || '')) {
      const mid = sub.slice(pre.length, sub.length - (post || '').length)
      const r = walk(v)
      if (r) return r.replace('*', mid)
    }
  }
  return null
}

function entryOf(pkgName) {
  const pkg = readPkg(pkgName)
  if (!pkg) return null
  const fromExports = pickExport(pkg, '')
  if (fromExports) {
    const p = path.join(nm, pkgName, fromExports)
    if (fs.existsSync(p)) return p
  }
  for (const field of ['module', 'main']) {
    if (pkg[field]) {
      const p = path.join(nm, pkgName, pkg[field])
      if (fs.existsSync(p)) return p
    }
  }
  const idx = path.join(nm, pkgName, 'index.js')
  return fs.existsSync(idx) ? idx : null
}

function subEntryOf(pkgName, sub) {
  const pkg = readPkg(pkgName)
  if (pkg) {
    const fromExports = pickExport(pkg, sub)
    if (fromExports) {
      const p = path.join(nm, pkgName, fromExports)
      if (fs.existsSync(p)) return p
    }
  }
  const base = path.join(nm, pkgName, sub)
  for (const c of [base, base + '.js', path.join(base, 'index.js')]) {
    if (fs.existsSync(c) && fs.statSync(c).isFile()) return c
  }
  return null
}

function resolveId(spec, importer) {
  // CSS 与 @fontsource 交给 cssPlugin
  if (spec.endsWith('.css') || spec.startsWith('@fontsource')) return null
  // 相对路径
  if (spec.startsWith('.') && importer) {
    const base = path.resolve(path.dirname(importer), spec)
    for (const c of [base, base + '.js', base + '.ts', base + '.tsx', path.join(base, 'index.js')]) {
      if (fs.existsSync(c) && fs.statSync(c).isFile()) return c
    }
    return null
  }
  // 裸包名（支持 @scope/name 与 name/subpath）
  const parts = spec.split('/')
  const isScoped = spec.startsWith('@')
  const pkgName = isScoped ? parts.slice(0, 2).join('/') : parts[0]
  const sub = spec.slice(pkgName.length).replace(/^\//, '')
  if (sub) {
    const hit = subEntryOf(pkgName, sub)
    if (hit) return hit
  } else {
    const hit = entryOf(pkgName)
    if (hit) return hit
  }
  return null
}

// ---------- CSS 插件：递归内联 @import，收集并输出单个 CSS ----------
const cssChunks = []

/** 递归展开 CSS 里的 @import（相对路径），返回可内联的 CSS 文本 */
function flattenCss(absPath, seen = new Set()) {
  if (!fs.existsSync(absPath) || seen.has(absPath)) return ''
  seen.add(absPath)
  let css = fs.readFileSync(absPath, 'utf8')

  css = css.replace(/@import\s+['"]([^'"]+)['"]\s*;?/g, (m, target) => {
    // @fontsource 走 npm 包，本沙箱无外网字体，直接丢弃（回退系统字体）
    if (target.startsWith('@fontsource')) return ''
    if (target.startsWith('http')) return ''
    const p = path.resolve(path.dirname(absPath), target)
    const inner = flattenCss(p, seen)
    // 把内层的 @import 提到外层之前（CSS 规范要求 @import 在最前）
    return inner
      ? inner.replace(/@charset[^;]+;/g, '').trimEnd()
      : ''
  })
  return css
}

const cssPlugin = {
  name: 'inline-css',
  resolveId(source, importer) {
    if (source.endsWith('.css') || source.startsWith('@fontsource')) {
      if (source.startsWith('@fontsource')) return '\0ignored-css'
      const abs = path.resolve(path.dirname(importer || path.join(src, 'main.tsx')), source)
      return '\0css:' + abs
    }
    return null
  },
  load(id) {
    if (id.startsWith('\0ignored-css')) return 'export default null'
    if (id.startsWith('\0css:')) {
      const abs = id.slice('\0css:'.length)
      cssChunks.push(flattenCss(abs))
      return 'export default null'
    }
    return null
  },
}

// ---------- TS/JSX 插件：调用 tsc 转译 ----------
// Rollup 不懂 TS/JSX，用 typescript 的 transpileModule 逐文件转译。
const ts = (await import('typescript')).default

const tsPlugin = {
  name: 'ts-transpile',
  async transform(code, id) {
    if (!/\.(ts|tsx|jsx)$/.test(id)) return null
    const out = ts.transpileModule(code, {
      compilerOptions: {
        target: ts.ScriptTarget.ES2020,
        module: ts.ModuleKind.ESNext,
        jsx: ts.JsxEmit.ReactJSX,
        esModuleInterop: true,
        allowJs: true,
      },
      fileName: id,
    })
    return { code: out.outputText, map: null }
  },
}

// ---------- 打包 ----------
console.log('开始 Rollup 打包…')

// 打包主入口（index.html 用）
const mainBundle = await rollup({
  input: path.join(src, 'main.tsx'),
  plugins: [
    cssPlugin,
    nodeResolve({ browser: true, extensions: ['.js', '.ts', '.tsx'], preferBuiltins: false }),
    commonjs(),
    replaceEnv,
    {
      name: 'ts-transpile',
      async transform(code, id) {
        if (!/\.(ts|tsx|jsx)$/.test(id)) return null
        const out = ts.transpileModule(code, {
          compilerOptions: {
            target: ts.ScriptTarget.ES2020,
            module: ts.ModuleKind.ESNext,
            jsx: ts.JsxEmit.ReactJSX,
            esModuleInterop: true,
            allowJs: true,
          },
          fileName: id,
        })
        return { code: out.outputText, map: null }
      },
    },
  ],
  onwarn(warning, warn) {
    if (warning.code === 'CIRCULAR_DEPENDENCY') return
    if (warning.code === 'THIS_IS_UNDEFINED') return
    if (warning.code === 'EMPTY_BUNDLE') return
    if (warning.code === 'MISSING_GLOBAL_NAME') return
    warn(warning)
  },
})

const { output } = await mainBundle.generate({ format: 'es', inlineDynamicImports: true })
const jsCode = output[0].code
fs.writeFileSync(path.join(dist, 'bundle.js'), jsCode, 'utf8')
console.log(`✓ bundle.js  ${(jsCode.length / 1024).toFixed(1)} KB`)
await mainBundle.close()

// 打包测试入口（e2e 脚本用），复用同一套插件
const testBundle = await rollup({
  input: path.join(src, '__test_entry.ts'),
  external: [],
  plugins: [
    cssPlugin,
    nodeResolve({ browser: true, extensions: ['.js', '.ts', '.tsx'], preferBuiltins: false }),
    commonjs(),
    replaceEnv,
    {
      name: 'ts-transpile',
      async transform(code, id) {
        if (!/\.(ts|tsx|jsx)$/.test(id)) return null
        const out = ts.transpileModule(code, {
          compilerOptions: {
            target: ts.ScriptTarget.ES2020,
            module: ts.ModuleKind.ESNext,
            jsx: ts.JsxEmit.ReactJSX,
            esModuleInterop: true,
            allowJs: true,
          },
          fileName: id,
        })
        return { code: out.outputText, map: null }
      },
    },
  ],
  onwarn() {},
})
const testOut = await testBundle.generate({ format: 'es', inlineDynamicImports: true })
fs.writeFileSync(path.join(dist, '__test.js'), testOut.output[0].code, 'utf8')
console.log(`✓ __test.js  ${(testOut.output[0].code.length / 1024).toFixed(1)} KB`)
await testBundle.close()

// CSS 内联成一个文件；:root 变量必须最先出现
let allCss = cssChunks.filter(Boolean).join('\n')
if (allCss.trim()) {
  // 把所有 @import/@charset 残留清掉（已内联）
  allCss = allCss.replace(/@import[^;]+;\s*/g, '').replace(/@charset[^;]+;\s*/g, '')
  fs.writeFileSync(path.join(dist, 'bundle.css'), allCss, 'utf8')
  console.log(`✓ bundle.css ${(allCss.length / 1024).toFixed(1)} KB`)
  const hasVars = /--sidebar-width\s*:/.test(allCss)
  const hasRoot = /:root\s*\{/.test(allCss)
  console.log(`  :root 定义：${hasRoot ? '✓' : '✗'}   CSS 变量：${hasVars ? '✓' : '✗'}`)
  if (!hasRoot || !hasVars) {
    console.error('\n✗ CSS 变量未内联，布局会塌陷。请检查 src/styles/tokens.css。')
    process.exit(1)
  }
}

// index.html
const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
<meta name="theme-color" content="#f9fbfc" />
<title>智才 · AI 数字化人才平台</title>
<link rel="stylesheet" href="/bundle.css" />
</head>
<body>
<div id="root"></div>
<script type="module" src="/bundle.js"></script>
</body>
</html>
`
fs.writeFileSync(path.join(dist, 'index.html'), html, 'utf8')
console.log('✓ index.html')

console.log('\n完成。启动：node scripts/serve-browser.mjs → http://127.0.0.1:5180/')