import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Empty, Loading, PageHeader, Panel } from '../components/ui'
import { knowledgeApi } from '../api/service'
import { useAuth } from '../store/auth'
import type { Citation, KnowledgeBase } from '../types'

/* ================= 类型 ================= */
interface ChatMsg {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  latencyMs?: number
  mode?: string
  streaming?: boolean
  error?: string
}

/** 知识库文档（管理用） */
interface KnowledgeDoc {
  id: number
  title: string
  version?: string
  chunk_count: number
  file_type?: string
  size?: number
}

/** 文档版本链条目 */
interface DocVersion {
  id: number
  title: string
  version: string
  is_latest: boolean
  effective_date?: string
  chunk_count: number
}

const SUGGESTIONS = [
  '晋升年限要求是什么？',
  '今年培训学时标准是多少？',
  '岗位说明书里对数据分析能力有哪些要求？',
  '新员工试用期考核不合格如何处理？',
]

let seq = 0
const nextId = () => `m${Date.now()}_${seq++}`

/* ================= 引用解析 ================= */
/** 把回答中的 [1][2] 变成可点击上标；换行保留为 <br> */
function renderAnswer(
  text: string,
  onCite: (index: number) => void,
  citations: Citation[],
): ReactNode[] {
  const nodes: ReactNode[] = []
  let key = 0
  const pushText = (raw: string) => {
    const lines = raw.split('\n')
    lines.forEach((line, i) => {
      if (i > 0) nodes.push(<br key={`br${key++}`} />)
      if (line) nodes.push(<span key={`tx${key++}`}>{line}</span>)
    })
  }

  const re = /\[(\d{1,2})\]/g
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(text)) !== null) {
    pushText(text.slice(last, m.index))
    const idx = Number(m[1])
    const known = citations.some((c) => c.index === idx)
    nodes.push(
      <sup key={`c${key++}`} style={{ lineHeight: 0 }}>
        <button
          onClick={() => onCite(idx)}
          title={known ? `引用 ${idx}，点击查看原文` : `引用 ${idx}（暂无原文）`}
          disabled={!known}
          aria-label={`查看引用 ${idx}`}
          style={{
            border: 0,
            background: known ? 'var(--pill-info-bg)' : 'transparent',
            color: known ? 'var(--pill-info-ink)' : 'var(--muted)',
            fontFamily: 'var(--font-mono)',
            fontSize: 10,
            lineHeight: '14px',
            padding: '0 3px',
            marginLeft: 1,
            borderRadius: 3,
            cursor: known ? 'pointer' : 'default',
            verticalAlign: 'super',
          }}
        >
          {idx}
        </button>
      </sup>,
    )
    last = m.index + m[0].length
  }
  pushText(text.slice(last))
  return nodes
}

/* ================= 新建知识库浮层 ================= */
function CreateBaseOverlay({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: (kb: KnowledgeBase) => void
}) {
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [desc, setDesc] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const submit = async () => {
    if (!name.trim()) {
      setErr('请填写知识库名称')
      return
    }
    setBusy(true)
    setErr('')
    try {
      const kb = await knowledgeApi.createBase({
        name: name.trim(),
        code: code.trim() || undefined,
        description: desc.trim() || undefined,
      })
      onCreated(kb)
      onClose()
    } catch (e) {
      setErr(e instanceof Error ? e.message : '新建知识库失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      role="presentation"
      onClick={onClose}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 60,
        padding: 24,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'color-mix(in srgb, var(--text) 30%, transparent)',
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="新建知识库"
        className="panel"
        onClick={(e) => e.stopPropagation()}
        style={{ width: 480, maxWidth: '100%', background: 'var(--surface)', position: 'relative' }}
      >
        <div className="panel__head">
          <div>
            <div className="panel__title">新建知识库</div>
            <div className="panel__desc">制度、岗位说明书、课件都可独立成库，检索时可勾选组合</div>
          </div>
          <div className="panel__action">
            <button className="btn btn--ghost btn--sm" onClick={onClose}>
              关闭
            </button>
          </div>
        </div>
        <div className="panel__body">
          <div className="stack" style={{ gap: 16 }}>
            <label className="field">
              <span className="field__label">名称</span>
              <input
                className="input"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 2026 版人才制度"
                autoFocus
              />
            </label>
            <label className="field">
              <span className="field__label">编码（可选）</span>
              <input
                className="input mono"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="KB006"
              />
            </label>
            <label className="field">
              <span className="field__label">说明（可选）</span>
              <textarea
                className="textarea"
                value={desc}
                onChange={(e) => setDesc(e.target.value)}
                placeholder="这个知识库收录什么内容、由谁维护"
              />
            </label>
            {err ? (
              <div style={{ color: 'var(--negative)', fontSize: 13 }} role="alert">
                {err}
              </div>
            ) : null}
          </div>
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, padding: '0 16px 16px' }}>
          <button className="btn" onClick={onClose} disabled={busy}>
            取消
          </button>
          <button className="btn btn--primary" onClick={() => void submit()} disabled={busy}>
            {busy ? '创建中…' : '创建'}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ================= 主页面 ================= */
export default function Knowledge() {
  const [bases, setBases] = useState<KnowledgeBase[]>([])
  const [baseState, setBaseState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [baseError, setBaseError] = useState('')
  const [selectedKb, setSelectedKb] = useState<number[]>([])
  const [createOpen, setCreateOpen] = useState(false)

  const [messages, setMessages] = useState<ChatMsg[]>([])
  const [input, setInput] = useState('')
  const [sessionId, setSessionId] = useState<number | string | undefined>(undefined)
  const [streaming, setStreaming] = useState(false)
  const [streamError, setStreamError] = useState('')
  const [activeCitation, setActiveCitation] = useState<number | null>(null)
  const [expandedMsg, setExpandedMsg] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const bottomRef = useRef<HTMLDivElement | null>(null)
  const citeRefs = useRef<Record<number, HTMLDivElement | null>>({})

  /* ---------- 权限检测：kb:manage 决定「纯问答」还是「问答+知识库管理」 ----------
     Bootstrap 保证进路由时 user 已加载，同步取即可，不会闪员工布局。
     只有 kb:read 的角色（员工等）只保留问答：没有知识库选择器、没有新建知识库、
     没有文档管理、没有右侧来源面板；提问时不带 kb_ids，
     后端按角色可见范围检索（visibility 过滤在后端做）。 */
  const [canManage] = useState(() => useAuth.getState().hasPerm('kb:manage'))
  const qaOnly = !canManage
  const [manageKbId, setManageKbId] = useState<number | null>(null)
  // 默认选中第一个库：上传/替换都必须先落到某个库上，「新建知识库」是库级操作，
  // 「上传文档」是文档级操作，两者不是并列关系，默认选好能少一层困惑。
  const [docList, setDocList] = useState<KnowledgeDoc[]>([])
  const [versionList, setVersionList] = useState<DocVersion[]>([])
  const [manageMsg, setManageMsg] = useState('')
  // 替换更新：填制度文号后，后端按文号自动升版（V1.0 → V2.0）并把旧版退出索引。
  // 不填文号就是「新增一篇」，旧文档不会被动 —— 这就是之前找不到替换入口的原因。
  // 检索参数属于「技术细节」，默认收起：HR 只需要上传，切多少片、召几条由系统按库类型定。
  // 文档管理改成浮层：原来它横在对话区顶部，占掉一大块高度，
  // 把问答框挤得很窄。现在收进「文档管理」按钮里，点开才出现。
  const [manageOpen, setManageOpen] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [replaceOpen, setReplaceOpen] = useState(false)
  const [replaceCode, setReplaceCode] = useState('')
  const [replaceDate, setReplaceDate] = useState('')
  const [replaceFiles, setReplaceFiles] = useState<File[]>([])
  const [replaceBusy, setReplaceBusy] = useState(false)
  const [tuning, setTuning] = useState(false)
  const [tuningForm, setTuningForm] = useState<Record<string, string>>({
    chunk_size: '',
    chunk_overlap: '',
    top_k: '',
    score_threshold: '',
    retrieval_mode: 'hybrid',
  })

  const loadBases = useCallback(async () => {
    setBaseState('loading')
    setBaseError('')
    try {
      const list = await knowledgeApi.bases()
      const arr = Array.isArray(list) ? list : []
      setBases(arr)
      setSelectedKb((cur) => (cur.length > 0 ? cur : arr.map((b) => b.id)))
      setBaseState('ready')
    } catch (e) {
      setBaseError(e instanceof Error ? e.message : '知识库加载失败')
      setBaseState('error')
    }
  }, [])

  useEffect(() => {
    void loadBases()
  }, [loadBases])

  // 只有需要管理/选择知识库的角色才拉列表；员工视图纯问答，不请求
  useEffect(() => {
    if (qaOnly) return
    void loadBases()
  }, [qaOnly, loadBases])

  /* ---------- 文档管理动作 ---------- */
  const loadDocs = useCallback(async (kbId: number) => {
    try {
      const res = await knowledgeApi.docs({ kb_id: kbId, page: 1, page_size: 100 })
      setDocList(res?.items ?? [])
    } catch {
      setDocList([])
    }
  }, [])

  const uploadDocs = useCallback(
    async (kbId: number, files: File[]) => {
      setManageMsg('')
      let ok = 0
      let fail = 0
      for (const f of files) {
        try {
          const form = new FormData()
          form.append('file', f)
          form.append('kb_id', String(kbId))
          await knowledgeApi.upload(form)
          ok++
        } catch {
          fail++
        }
      }
      setManageMsg(fail ? `✗ ${fail} 个上传失败` : `✓ 已上传 ${ok} 个文档并完成切片入库`)
      void loadDocs(kbId)
      void loadBases()
    },
    [loadDocs, loadBases],
  )

  const doReplace = useCallback(
    async (kbId: number) => {
      if (!replaceFiles.length) {
        setManageMsg('✗ 先选择要上传的文件')
        return
      }
      setReplaceBusy(true)
      setManageMsg('')
      let ok = 0
      let fail = 0
      const done: string[] = []
      for (const f of replaceFiles) {
        try {
          const form = new FormData()
          form.append('file', f)
          form.append('kb_id', String(kbId))
          if (replaceCode.trim()) form.append('doc_code', replaceCode.trim())
          if (replaceDate.trim()) form.append('effective_date', replaceDate.trim())
          form.append('supersede', 'true')
          const res = await knowledgeApi.upload(form)
          ok++
          done.push(`${res?.title ?? f.name} → ${res?.version ?? '新文档'}`)
        } catch {
          fail++
        }
      }
      setReplaceBusy(false)
      setManageMsg(
        fail
          ? `✗ ${fail} 个上传失败`
          : `✓ 已更新 ${ok} 个文档${done.length ? `：${done.join('；')}` : ''}`,
      )
      setReplaceFiles([])
      void loadDocs(kbId)
      void loadBases()
    },
    [replaceFiles, replaceCode, replaceDate, loadDocs, loadBases],
  )

  const removeDoc = useCallback(
    async (docId: number) => {
      if (!manageKbId) return
      setManageMsg('')
      try {
        await knowledgeApi.removeDoc(docId)
        setManageMsg('✓ 已删除')
        void loadDocs(manageKbId)
        void loadBases()
      } catch (e) {
        setManageMsg(`✗ ${e instanceof Error ? e.message : '删除失败'}`)
      }
    },
    [manageKbId, loadDocs, loadBases],
  )

  const loadVersions = useCallback(async (docId: number) => {
    try {
      const res = await knowledgeApi.docVersions(docId)
      setVersionList(Array.isArray(res) ? res : [])
    } catch {
      setVersionList([])
    }
  }, [])

  const runTuning = useCallback(
    async (kbId: number) => {
      if (!kbId) return
      setTuning(true)
      setManageMsg('')
      try {
        const body: Record<string, unknown> = {}
        for (const [k, v] of Object.entries(tuningForm)) {
          if (v !== '') body[k] = k === 'retrieval_mode' ? v : Number(v)
        }
        await knowledgeApi.tuneKb(kbId, body)
        setManageMsg('✓ 参数已保存，索引重建完成')
        void loadBases()
        void loadDocs(kbId)
      } catch (e) {
        setManageMsg(`✗ ${e instanceof Error ? e.message : '保存失败'}`)
      } finally {
        setTuning(false)
      }
    },
    [tuningForm, loadBases],
  )

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages])

  useEffect(
    () => () => {
      abortRef.current?.abort()
    },
    [],
  )

  const toggleKb = (id: number) => {
    setSelectedKb((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  }

  /** 流式提问；失败回退到非流式接口 */
  const ask = async (question: string) => {
    const q = question.trim()
    if (!q || streaming) return
    setInput('')
    setStreamError('')
    setActiveCitation(null)
    setExpandedMsg(null)
    const uid = nextId()
    const aid = nextId()
    setMessages((prev) => [
      ...prev,
      { id: uid, role: 'user', content: q, citations: [] },
      { id: aid, role: 'assistant', content: '', citations: [], streaming: true },
    ])

    const patch = (fn: (m: ChatMsg) => ChatMsg) =>
      setMessages((prev) => prev.map((m) => (m.id === aid ? fn(m) : m)))

    setStreaming(true)
    const started = Date.now()
    const ctrl = new AbortController()
    abortRef.current = ctrl
    let tokens = ''
    const citations: Citation[] = []
    let streamOk = false

    try {
      await knowledgeApi.stream(
        { question: q, kb_ids: qaOnly ? undefined : selectedKb, session_id: sessionId },
        (evt) => {
          const type = String(evt.type ?? '')
          if (type === 'start') {
            streamOk = true
            if (evt.session_id !== undefined) setSessionId(evt.session_id as number | string)
          } else if (type === 'token') {
            streamOk = true
            const piece = String(evt.text ?? evt.content ?? evt.delta ?? '')
            if (piece) {
              tokens += piece
              patch((m) => ({ ...m, content: tokens }))
            }
          } else if (type === 'citation') {
            const raw = (evt.citation ?? evt) as Record<string, unknown>
            const next: Citation = {
              index: Number(raw.index ?? citations.length + 1),
              doc_id: Number(raw.doc_id ?? 0),
              doc_title: String(raw.doc_title ?? raw.title ?? '未命名文档'),
              chunk_text: String(raw.chunk_text ?? raw.snippet ?? raw.text ?? ''),
              score: Number(raw.score ?? 0),
              page: raw.page === undefined ? undefined : Number(raw.page),
            }
            if (!citations.some((c) => c.index === next.index)) citations.push(next)
            else {
              const i = citations.findIndex((c) => c.index === next.index)
              citations[i] = next
            }
            patch((m) => ({ ...m, citations: [...citations] }))
          } else if (type === 'end' || type === 'done') {
            streamOk = true
            if (evt.session_id !== undefined) setSessionId(evt.session_id as number | string)
            const latency = Number(evt.latency_ms ?? evt.duration_ms ?? 0)
            patch((m) => ({
              ...m,
              streaming: false,
              latencyMs: latency > 0 ? latency : Date.now() - started,
              mode: evt.mode ? String(evt.mode) : m.mode,
              content: m.content || tokens,
            }))
          } else if (type === 'error') {
            throw new Error(String(evt.message ?? '知识库检索失败'))
          }
        },
        ctrl.signal,
      )
      if (!streamOk) throw new Error('流式返回为空')
      const latency = Date.now() - started
      patch((m) => ({
        ...m,
        streaming: false,
        latencyMs: m.latencyMs ?? latency,
        content: m.content || tokens || '（没有返回内容）',
      }))
    } catch (e) {
      if (ctrl.signal.aborted) {
        patch((m) => ({ ...m, streaming: false }))
        setStreaming(false)
        return
      }
      // 流式不可用 → 退化为一次性查询
      try {
        const res = await knowledgeApi.query({
          question: q,
          kb_ids: qaOnly ? undefined : selectedKb,
          session_id: sessionId,
        })
        if (res.session_id !== undefined) setSessionId(res.session_id)
        patch((m) => ({
          ...m,
          content: res.answer || '（没有返回内容）',
          citations: res.citations ?? [],
          latencyMs: res.latency_ms,
          mode: res.mode,
          streaming: false,
        }))
      } catch (e2) {
        const msg = e2 instanceof Error ? e2.message : '问答失败'
        patch((m) => ({ ...m, streaming: false, error: msg }))
        setStreamError(msg)
      }
    } finally {
      setStreaming(false)
      abortRef.current = null
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    void ask(input)
  }

  const citationMsg = useMemo(
    () => [...messages].reverse().find((m) => m.role === 'assistant' && m.citations.length > 0) ?? null,
    [messages],
  )
  const shownCitations = citationMsg?.citations ?? []

  // 点回答里的 [1]：展开这条回答的引用原文；有右侧来源面板时再滚动过去
  const focusCitation = (index: number, msgId?: string) => {
    setActiveCitation(index)
    if (msgId) setExpandedMsg(msgId)
    const el = citeRefs.current[index]
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }

  return (
    <>
      <PageHeader
        title="知识库问答"
        sub="基于私有知识库作答，未命中的问题会如实拒答 · 每条回答可回溯到切片原文"
        actions={
          qaOnly ? null : (
            <>
              <button className="btn" onClick={() => void loadBases()}>
                刷新
              </button>
              <button className="btn" onClick={() => setCreateOpen(true)}>
                新建知识库
              </button>
              <button className="btn btn--primary" onClick={() => setManageOpen(true)}>
                文档管理
              </button>
            </>
          )
        }
      />

      <div
        className="grid"
        style={{
          gridTemplateColumns: qaOnly ? 'minmax(0, 1fr)' : '250px minmax(0, 1fr) 330px',
          gap: 16,
          height: 'calc(100vh - 210px)',
          minHeight: 500,
          alignItems: 'stretch',
        }}
      >
        {/* ---------- 左：知识库列表（仅管理角色；员工只问答，不选库） ---------- */}
        {qaOnly ? null : (
          <Panel title="知识库" desc="勾选参与检索的库" flush>
          <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
            <div style={{ padding: '4px 16px 8px', overflowY: 'auto', flex: 1 }}>
              {baseState === 'loading' ? <Loading rows={4} /> : null}
              {baseState === 'error' ? (
                <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
                  <span>{baseError}</span>
                  <button className="btn btn--sm" onClick={() => void loadBases()}>
                    重试
                  </button>
                </div>
              ) : null}
              {baseState === 'ready' && bases.length === 0 ? (
                <Empty>还没有知识库，先新建一个并上传制度文档。</Empty>
              ) : null}
              {baseState === 'ready'
                ? bases.map((b) => {
                    const on = selectedKb.includes(b.id)
                    return (
                      <label
                        key={b.id}
                        style={{
                          display: 'block',
                          padding: '10px 8px',
                          marginBottom: 4,
                          borderRadius: 'var(--radius-control)',
                          background: on ? 'var(--active)' : 'transparent',
                          cursor: 'pointer',
                        }}
                      >
                        <div className="row" style={{ gap: 8, alignItems: 'flex-start' }}>
                          <input
                            type="checkbox"
                            checked={on}
                            onChange={() => toggleKb(b.id)}
                            style={{ marginTop: 3 }}
                          />
                          <div style={{ minWidth: 0 }}>
                            <div style={{ fontSize: 13, fontWeight: on ? 500 : 400 }}>{b.name}</div>
                            <div className="small muted mono" style={{ fontSize: 11 }}>
                              {b.code}
                            </div>
                            <div className="small muted num" style={{ fontSize: 11.5, marginTop: 2 }}>
                              {b.doc_count} 篇文档 · {b.chunk_count} 个切片
                            </div>
                          </div>
                        </div>
                      </label>
                    )
                  })
                : null}
            </div>
            <div style={{ padding: '10px 16px', borderTop: '1px solid var(--border)' }} className="small muted">
              已选 {selectedKb.length} / {bases.length} 个库
              <button
                className="link-btn"
                style={{ marginLeft: 8, fontSize: 12 }}
                onClick={() => setSelectedKb(selectedKb.length === bases.length ? [] : bases.map((b) => b.id))}
              >
                {selectedKb.length === bases.length ? '全不选' : '全选'}
              </button>
            </div>
          </div>
        </Panel>
        )}

        {/* ---------- 中：对话区 ---------- */}
        <div
          className="panel"
          style={{
            display: 'flex',
            flexDirection: 'column',
            minHeight: 0,
            overflow: 'hidden',
            ...(qaOnly ? { maxWidth: 920, margin: '0 auto', width: '100%' } : null),
          }}
        >
          <div className="panel__head">
            <div>
              <div className="panel__title">制度与岗位问答</div>
              <div className="panel__desc">
                {qaOnly ? '回答仅来自你有权查看的知识库，引用编号可点击展开原文' : '回答仅来自勾选的知识库，引用编号可点击溯源'}
              </div>
            </div>
            <div className="panel__action">
              {messages.length > 0 ? (
                <button
                  className="link-btn"
                  onClick={() => {
                    setMessages([])
                    setSessionId(undefined)
                    setActiveCitation(null)
                  }}
                >
                  清空会话
                </button>
              ) : null}
            </div>
          </div>

          {/* ---------- 文档管理（上传 / 删除 / 版本 / 调优） ---------- */}
          {canManage && manageOpen ? (
            <div
              role="dialog"
              aria-modal="true"
              aria-label="文档管理"
              onClick={() => setManageOpen(false)}
              style={{
                position: 'fixed',
                inset: 0,
                zIndex: 80,
                display: 'flex',
                alignItems: 'flex-start',
                justifyContent: 'flex-end',
                padding: 24,
                background: 'color-mix(in srgb, var(--text) 26%, transparent)',
              }}
            >
            <div
              onClick={(e) => e.stopPropagation()}
              className="panel"
              style={{
                width: 460,
                maxWidth: '100%',
                maxHeight: 'calc(100vh - 96px)',
                overflowY: 'auto',
                padding: 14,
                background: 'var(--surface)',
                boxShadow: '0 18px 48px rgb(0 0 0 / 22%)',
              }}
            >
              <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <span className="small strong">文档管理</span>
                <span className="small muted" style={{ fontSize: 11.5 }}>
                  知识库是容器，文档是内容：先选库，再往库里传
                </span>
                <button
                  className="btn btn--ghost btn--sm"
                  style={{ marginLeft: 'auto' }}
                  onClick={() => setManageOpen(false)}
                >
                  关闭
                </button>
                <select
                  className="select"
                  style={{ width: 180, height: 28, fontSize: 12 }}
                  value={manageKbId ?? ''}
                  onChange={(e) => {
                    setManageKbId(Number(e.target.value))
                    setDocList([])
                    void loadDocs(Number(e.target.value))
                  }}
                >
                  <option value="">选择知识库…</option>
                  {bases.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}（{b.doc_count} 篇）
                    </option>
                  ))}
                </select>
                <label
                  className="btn btn--sm"
                  style={{
                    cursor: manageKbId ? 'pointer' : 'not-allowed',
                    opacity: manageKbId ? 1 : 0.5,
                  }}
                  title={manageKbId ? '把文档加入当前选中的知识库' : '请先在左侧选择知识库'}
                >
                  上传文档
                  <input
                    type="file"
                    accept=".md,.txt,.docx,.pdf,.xlsx"
                    multiple
                    style={{ display: 'none' }}
                    disabled={!manageKbId}
                    onChange={(e) => {
                      const files = Array.from(e.target.files || [])
                      if (!manageKbId) {
                        setManageMsg('✗ 请先在左侧选择要加入的知识库')
                      } else if (files.length) {
                        void uploadDocs(manageKbId, files)
                      }
                      e.target.value = ''
                    }}
                  />
                </label>
                <span className="small muted" style={{ fontSize: 11.5 }}>
                  上传即自动切片入库，无需手动重建
                </span>
                {manageMsg ? (
                  <span className="small" style={{ color: manageMsg.startsWith('✗') ? 'var(--negative)' : 'var(--positive)' }}>
                    {manageMsg}
                  </span>
                ) : null}
              </div>

              {/* 替换更新：填制度文号 = 自动升版替换；不填 = 新增一篇 */}
              {manageKbId ? (
                <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                  <button
                    className="btn btn--sm"
                    type="button"
                    onClick={() => setReplaceOpen((v) => !v)}
                  >
                    {replaceOpen ? '收起替换面板' : '替换更新制度'}
                  </button>
                  <span className="small muted">
                    填制度文号上传 → 自动升版，旧版本退出检索；不填则作为新文档追加
                  </span>
                </div>
              ) : null}
              {replaceOpen && manageKbId ? (
                <div
                  className="row"
                  style={{ gap: 10, marginTop: 8, flexWrap: 'wrap', alignItems: 'flex-end', padding: 10, border: '1px dashed var(--border)', borderRadius: 'var(--radius-control)' }}
                >
                  <label className="field" style={{ minWidth: 160 }}>
                    <span className="field__label small">制度文号（如 人才发〔2026〕1号）</span>
                    <input
                      className="input"
                      style={{ height: 30, fontSize: 12 }}
                      value={replaceCode}
                      onChange={(e) => setReplaceCode(e.target.value)}
                      placeholder="与旧版保持一致才会升版"
                    />
                  </label>
                  <label className="field" style={{ minWidth: 150 }}>
                    <span className="field__label small">生效日期</span>
                    <input
                      className="input"
                      type="date"
                      style={{ height: 30, fontSize: 12 }}
                      value={replaceDate}
                      onChange={(e) => setReplaceDate(e.target.value)}
                    />
                  </label>
                  <label className="field" style={{ flex: 1, minWidth: 200 }}>
                    <span className="field__label small">新版文件（.md / .txt / .docx / .pdf / .xlsx）</span>
                    <input
                      className="input"
                      type="file"
                      accept=".md,.txt,.docx,.pdf,.xlsx"
                      multiple
                      style={{ height: 30, fontSize: 12, paddingTop: 4 }}
                      onChange={(e) => setReplaceFiles(Array.from(e.target.files || []))}
                    />
                  </label>
                  <button
                    className="btn btn--primary btn--sm"
                    type="button"
                    disabled={replaceBusy || !replaceFiles.length}
                    onClick={() => void doReplace(manageKbId)}
                  >
                    {replaceBusy ? '上传中…' : '上传并替换'}
                  </button>
                </div>
              ) : null}

              {/* 高级设置：切片/召回参数默认收起 —— 这些是工程参数，不该让 HR 做选择题 */}
              {manageKbId ? (
                <div className="row" style={{ gap: 10, marginTop: 8, alignItems: 'center' }}>
                  <button
                    className="link-btn"
                    type="button"
                    style={{ fontSize: 12 }}
                    onClick={() => setAdvancedOpen((v) => !v)}
                  >
                    {advancedOpen ? '收起高级设置' : '高级设置（不了解就别动）'}
                  </button>
                  <span className="small muted" style={{ fontSize: 11.5 }}>
                    默认按知识库类型已调好，上传后立刻可用
                  </span>
                </div>
              ) : null}
              {manageKbId && advancedOpen ? (
                <div className="row" style={{ gap: 12, marginTop: 8, flexWrap: 'wrap' }}>
                  {[
                    ['chunk_size', '切片长度', 120, 1200],
                    ['chunk_overlap', '重叠', 0, 400],
                    ['top_k', '召回数', 1, 20],
                    ['score_threshold', '阈值', 0, 1],
                  ].map(([key, label, min, max]) => (
                    <label key={String(key)} className="row" style={{ gap: 6, fontSize: 12 }}>
                      <span className="muted">{String(label)}</span>
                      <input
                        className="input"
                        style={{ width: 74, height: 26, fontSize: 12 }}
                        type="number"
                        min={Number(min)}
                        max={Number(max)}
                        step={String(key) === 'score_threshold' ? 0.05 : 1}
                        value={tuningForm[String(key)] ?? ''}
                        onChange={(e) =>
                          setTuningForm((f) => ({ ...f, [String(key)]: e.target.value }))
                        }
                      />
                    </label>
                  ))}
                  <label className="row" style={{ gap: 6, fontSize: 12 }}>
                    <span className="muted">检索模式</span>
                    <select
                      className="select"
                      style={{ width: 110, height: 26, fontSize: 12 }}
                      value={tuningForm.retrieval_mode ?? 'hybrid'}
                      onChange={(e) => setTuningForm((f) => ({ ...f, retrieval_mode: e.target.value }))}
                    >
                      <option value="hybrid">混合</option>
                      <option value="semantic">语义</option>
                      <option value="keyword">关键词</option>
                    </select>
                  </label>
                  <button
                    className="btn btn--sm"
                    disabled={tuning}
                    onClick={() => manageKbId && void runTuning(manageKbId)}
                  >
                    {tuning ? '重建中…' : '应用并重建索引'}
                  </button>
                </div>
              ) : null}

              {/* 文档列表 */}
              {docList.length ? (
                <div style={{ marginTop: 10, maxHeight: 150, overflowY: 'auto' }}>
                  {docList.map((d) => (
                    <div
                      key={d.id}
                      className="row"
                      style={{ gap: 8, padding: '5px 0', borderBottom: '1px solid var(--rule)', fontSize: 12 }}
                    >
                      <span style={{ minWidth: 0, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {d.title}
                      </span>
                      <span className="muted mono num" style={{ fontSize: 11 }}>
                        {d.chunk_count} 切片
                      </span>
                      {d.version && d.version !== 'V1.0' ? (
                        <span className="pill pill--info" style={{ height: 18, fontSize: 10.5 }}>
                          {d.version}
                        </span>
                      ) : null}
                      <button
                        className="link-btn"
                        style={{ fontSize: 11.5 }}
                        onClick={() => void loadVersions(d.id)}
                      >
                        版本
                      </button>
                      <button
                        className="link-btn"
                        style={{ fontSize: 11.5, color: 'var(--negative)' }}
                        onClick={() => void removeDoc(d.id)}
                      >
                        删除
                      </button>
                    </div>
                  ))}
                </div>
              ) : manageKbId ? (
                <div className="small muted" style={{ marginTop: 8 }}>
                  该库暂无文档，点「上传文档」导入制度文件（.md / .txt / .docx / .pdf / .xlsx）。
                </div>
              ) : null}

              {/* 版本链 */}
              {versionList.length ? (
                <div style={{ marginTop: 10, padding: 8, background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 'var(--radius-control)' }}>
                  <div className="small strong" style={{ marginBottom: 4 }}>
                    {versionList[0].title} — 版本链
                  </div>
                  {versionList.map((v) => (
                    <div key={v.id} className="row small" style={{ gap: 8 }}>
                      <span className="mono">{v.version}</span>
                      {v.is_latest ? <span className="pill pill--positive" style={{ height: 18, fontSize: 10.5 }}>最新</span> : <span className="muted">历史</span>}
                      <span className="muted">{v.effective_date ? v.effective_date.slice(0, 10) : '—'}</span>
                      <span className="muted num">{v.chunk_count} 切片</span>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
            </div>
          ) : null}

          <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '8px 16px 16px' }}>
            {messages.length === 0 ? (
              <div style={{ height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 18 }}>
                <div style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: 15, fontWeight: 500 }}>问制度、问岗位、问培训标准</div>
                  <div className="small muted" style={{ marginTop: 6 }}>
                    基于私有知识库作答，未命中的问题会如实拒答
                  </div>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 10 }}>
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      onClick={() => void ask(s)}
                      disabled={streaming}
                      style={{
                        textAlign: 'left',
                        padding: '12px 14px',
                        fontSize: 13,
                        lineHeight: 1.5,
                        background: 'var(--surface)',
                        border: '1px solid var(--border)',
                        borderRadius: 'var(--radius-control)',
                        cursor: 'pointer',
                        color: 'var(--text)',
                      }}
                    >
                      {s}
                    </button>
                  ))}
                </div>
                <div className="small muted" style={{ textAlign: 'center', lineHeight: 1.7 }}>
                  没有命中的问题会直接回复「知识库中未找到依据」，不会编造条文。
                </div>
              </div>
            ) : (
              <div className="stack" style={{ gap: 18 }}>
                {messages.map((m) => {
                  if (m.role === 'user') {
                    return (
                      <div key={m.id} style={{ display: 'flex', justifyContent: 'flex-end' }}>
                        <div
                          style={{
                            maxWidth: '78%',
                            padding: '10px 14px',
                            fontSize: 13.5,
                            lineHeight: 1.65,
                            background: 'var(--raised)',
                            borderRadius: 'var(--radius-card)',
                            whiteSpace: 'pre-wrap',
                          }}
                        >
                          {m.content}
                        </div>
                      </div>
                    )
                  }
                  return (
                    <div key={m.id} style={{ display: 'flex', justifyContent: 'flex-start' }}>
                      <div
                        style={{
                          maxWidth: '86%',
                          padding: '12px 16px',
                          fontSize: 13.5,
                          lineHeight: 1.75,
                          background: 'var(--surface)',
                          border: '1px solid var(--border)',
                          borderRadius: 'var(--radius-card)',
                        }}
                      >
                        {m.error ? (
                          <div style={{ color: 'var(--negative)' }}>
                            检索失败：{m.error}
                            <button
                              className="link-btn"
                              style={{ marginLeft: 8, fontSize: 12 }}
                              onClick={() => void ask(messages[messages.indexOf(m) - 1]?.content ?? '')}
                            >
                              重试
                            </button>
                          </div>
                        ) : m.content ? (
                          <div>
                            {m.mode && m.mode !== 'llm' ? (
                              <div className="small" style={{ marginBottom: 8, color: 'var(--warning)', lineHeight: 1.5 }}>
                                未使用模型。先看条款编号和标题，原文对不上就当没有回答。
                              </div>
                            ) : null}
                            <div style={{ whiteSpace: 'pre-wrap' }}>
                              {renderAnswer(m.content, (idx) => focusCitation(idx, m.id), m.citations)}
                            </div>
                          </div>
                        ) : (
                          <div className="muted small">
                            {m.streaming ? '正在检索知识库并组织回答…' : '（没有返回内容）'}
                          </div>
                        )}

                        {m.citations.length > 0 ? (
                          <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--rule)' }}>
                            <button
                              className="link-btn"
                              style={{ fontSize: 12 }}
                              onClick={() => setExpandedMsg((cur) => (cur === m.id ? null : m.id))}
                              aria-expanded={expandedMsg === m.id}
                            >
                              引用来源 {m.citations.length} 条 · 耗时 {m.latencyMs ?? '–'} ms
                              {m.streaming ? ' · 生成中' : ''} · {expandedMsg === m.id ? '收起' : '展开原文'}
                            </button>
                            {expandedMsg === m.id ? (
                              <ul className="stack" style={{ gap: 8, marginTop: 10 }}>
                                {m.citations.map((c) => (
                                  <li key={c.index} className="small" style={{ lineHeight: 1.6 }}>
                                    <div className="row" style={{ gap: 6 }}>
                                      <span className="mono" style={{ color: 'var(--pill-info-ink)' }}>
                                        [{c.index}]
                                      </span>
                                      <span>{c.doc_title}</span>
                                      <span className="muted num" style={{ marginLeft: 'auto' }}>
                                        相似度 {c.score.toFixed(3)}
                                      </span>
                                    </div>
                                    <div className="muted" style={{ marginTop: 3, whiteSpace: 'pre-wrap' }}>
                                      {c.chunk_text.slice(0, 160)}
                                      {c.chunk_text.length > 160 ? '…' : ''}
                                    </div>
                                  </li>
                                ))}
                              </ul>
                            ) : null}
                          </div>
                        ) : m.streaming ? null : (
                          <div className="row small muted" style={{ marginTop: 10, paddingTop: 8, borderTop: '1px solid var(--rule)' }}>
                            <span>未命中知识库依据 · 耗时 {m.latencyMs ?? '–'} ms</span>
                          </div>
                        )}
                      </div>
                    </div>
                  )
                })}
                <div ref={bottomRef} />
              </div>
            )}
          </div>

          {streamError ? (
            <div style={{ padding: '0 16px 8px', color: 'var(--negative)', fontSize: 12.5 }} role="alert">
              {streamError}
            </div>
          ) : null}

          <form
            onSubmit={onSubmit}
            style={{ borderTop: '1px solid var(--border)', padding: '12px 16px', display: 'flex', gap: 8, alignItems: 'flex-end' }}
          >
            <textarea
              className="textarea"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  void ask(input)
                }
              }}
              placeholder="问一句制度或岗位相关的问题，Enter 发送，Shift + Enter 换行"
              style={{ minHeight: 44, maxHeight: 120, flex: 1 }}
              disabled={streaming}
              aria-label="提问输入框"
            />
            <button className="btn btn--primary" type="submit" disabled={streaming || !input.trim()}>
              {streaming ? '生成中…' : '发送'}
            </button>
          </form>
          <div
            className="small muted"
            style={{ padding: '0 16px 10px', fontSize: 11.5, lineHeight: 1.6 }}
          >
            {qaOnly
              ? '基于私有知识库作答，未命中的问题会如实拒答；点回答里的引用编号可展开对应原文。'
              : '基于私有知识库作答，未命中的问题会如实拒答；引用编号对应右侧切片原文。'}
          </div>
        </div>

        {/* ---------- 右：引用来源（仅管理角色；员工在回答里直接展开原文） ---------- */}
        {qaOnly ? null : (
          <Panel title="引用来源" desc={citationMsg ? `最近一次回答的 ${shownCitations.length} 条依据` : '回答引用的切片原文'} flush>
          <div style={{ height: '100%', minHeight: 0, overflowY: 'auto', padding: '4px 16px 16px' }}>
            {shownCitations.length === 0 ? (
              <div className="small muted" style={{ lineHeight: 1.8, paddingTop: 6 }}>
                提问后，命中的文档切片会出现在这里：
                <ul className="stack" style={{ gap: 6, marginTop: 8 }}>
                  <li>· 文档标题与页码</li>
                  <li>· 切片原文，可直接核对条文</li>
                  <li>· 相似度得分，判断依据强弱</li>
                </ul>
              </div>
            ) : (
              <ul className="stack" style={{ gap: 12 }}>
                {shownCitations.map((c) => {
                  const on = activeCitation === c.index
                  return (
                    <li key={c.index}>
                      <div
                        ref={(el) => {
                          citeRefs.current[c.index] = el
                        }}
                        onClick={() => setActiveCitation(c.index)}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') setActiveCitation(c.index)
                        }}
                        style={{
                          padding: '10px 12px',
                          borderRadius: 'var(--radius-control)',
                          border: `1px solid ${on ? 'var(--text)' : 'var(--border)'}`,
                          background: on ? 'var(--active)' : 'var(--surface)',
                          cursor: 'pointer',
                          transition: 'background-color 120ms ease, border-color 120ms ease',
                        }}
                      >
                        <div className="row" style={{ gap: 6, marginBottom: 4 }}>
                          <span className="mono small" style={{ color: 'var(--pill-info-ink)' }}>
                            [{c.index}]
                          </span>
                          <span style={{ fontSize: 12.5, fontWeight: 500, lineHeight: 1.4 }}>{c.doc_title}</span>
                          {c.page !== undefined ? <span className="small muted num">第 {c.page} 页</span> : null}
                        </div>
                        <div className="small muted" style={{ lineHeight: 1.7, whiteSpace: 'pre-wrap' }}>
                          {c.chunk_text}
                        </div>
                        <div className="row small muted" style={{ marginTop: 6, justifyContent: 'space-between' }}>
                          <span>相似度</span>
                          <span className="num">{c.score.toFixed(3)}</span>
                        </div>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </Panel>
        )}
      </div>

      {createOpen ? (
        <CreateBaseOverlay
          onClose={() => setCreateOpen(false)}
          onCreated={(kb) => {
            setBases((prev) => [kb, ...prev])
            setSelectedKb((prev) => [...prev, kb.id])
          }}
        />
      ) : null}
    </>
  )
}
