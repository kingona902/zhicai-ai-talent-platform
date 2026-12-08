/**
 * 统一 API 客户端
 * - 自动附带 Bearer Token
 * - 统一解包 {code,message,data}
 * - 401 自动清理登录态并跳转
 */
const BASE = '/api/v1'

export interface ApiEnvelope<T> {
  code: number
  message: string
  data: T
  traceId?: string
  timestamp?: number
}

export class ApiError extends Error {
  code: number
  status: number
  traceId?: string
  constructor(message: string, code = -1, status = 0, traceId?: string) {
    super(message)
    this.code = code
    this.status = status
    this.traceId = traceId
  }
}

const TOKEN_KEY = 'zt_token'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

let onUnauthorized: (() => void) | null = null
export function registerUnauthorized(fn: () => void) {
  onUnauthorized = fn
}

function qs(params?: Record<string, unknown>): string {
  if (!params) return ''
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    sp.append(k, String(v))
  }
  const s = sp.toString()
  return s ? `?${s}` : ''
}

async function request<T>(
  path: string,
  init: RequestInit & { params?: Record<string, unknown> } = {},
): Promise<T> {
  const { params, ...rest } = init
  const headers = new Headers(rest.headers || {})
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (!(rest.body instanceof FormData) && rest.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  let res: Response
  try {
    res = await fetch(`${BASE}${path}${qs(params)}`, { ...rest, headers })
  } catch (e) {
    throw new ApiError('网络连接失败，请确认后端服务已启动（127.0.0.1:8000）', -1, 0)
  }

  const text = await res.text()
  let body: ApiEnvelope<T> | null = null
  try {
    body = text ? (JSON.parse(text) as ApiEnvelope<T>) : null
  } catch {
    body = null
  }

  if (res.status === 401) {
    setToken(null)
    onUnauthorized?.()
    throw new ApiError(body?.message || '登录已过期，请重新登录', 401, 401)
  }

  if (!res.ok) {
    throw new ApiError(
      body?.message || `请求失败（HTTP ${res.status}）`,
      body?.code ?? res.status,
      res.status,
      body?.traceId,
    )
  }

  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) {
      throw new ApiError(body.message || '业务处理失败', body.code, res.status, body.traceId)
    }
    return body.data
  }
  return body as unknown as T
}

export const http = {
  get: <T>(path: string, params?: Record<string, unknown>) =>
    request<T>(path, { method: 'GET', params }),
  post: <T>(path: string, data?: unknown) =>
    request<T>(path, { method: 'POST', body: data ? JSON.stringify(data) : undefined }),
  put: <T>(path: string, data?: unknown) =>
    request<T>(path, { method: 'PUT', body: data ? JSON.stringify(data) : undefined }),
  del: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData, params?: Record<string, unknown>) =>
    request<T>(path, { method: 'POST', body: form, params }),
}

/** SSE：通过 fetch 流式读取（EventSource 无法带 Authorization 头） */
export async function streamSSE(
  path: string,
  body: unknown,
  onEvent: (evt: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const token = getToken()
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok || !res.body) {
    throw new ApiError(`流式请求失败（HTTP ${res.status}）`, res.status, res.status)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''
    for (const part of parts) {
      const line = part
        .split('\n')
        .filter((l) => l.startsWith('data:'))
        .map((l) => l.slice(5).trim())
        .join('')
      if (!line) continue
      try {
        onEvent(JSON.parse(line))
      } catch {
        onEvent({ type: 'token', text: line })
      }
    }
  }
}
