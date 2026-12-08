import { create } from 'zustand'
import { getToken, setToken } from '../api/client'
import type { CurrentUser } from '../types'

interface AuthState {
  user: CurrentUser | null
  token: string | null
  loading: boolean
  setAuth: (token: string, user: CurrentUser) => void
  setUser: (user: CurrentUser) => void
  clear: () => void
  hasPerm: (perm: string) => boolean
}

export const useAuth = create<AuthState>((set, get) => ({
  user: null,
  token: getToken(),
  // 本机已有 token 时才需要等待 /auth/me 校验；
  // 没有 token 时无需等待（否则首次打开会一直停在骨架屏）。
  loading: Boolean(getToken()),
  setAuth: (token, user) => {
    setToken(token)
    set({ token, user, loading: false })
  },
  setUser: (user) => set({ user, loading: false }),
  clear: () => {
    setToken(null)
    set({ token: null, user: null, loading: false })
  },
  hasPerm: (perm) => {
    const u = get().user
    if (!u) return false
    if (u.role === 'admin') return true
    return u.perms?.includes(perm) ?? false
  },
}))
