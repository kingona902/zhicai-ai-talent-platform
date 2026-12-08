import { http } from './client'
import type {
  AiCallLog,
  AiStats,
  AgentRun,
  AgentSpec,
  AuditLog,
  LoginResult,
  CurrentUser,
  ModelConfig,
  PromptTemplate,
  SkillDef,
  SkillFlowRun,
} from '../types'

export const authApi = {
  login: (username: string, password: string) =>
    http.post<LoginResult>('/auth/login', { username, password }),
  me: () => http.get<CurrentUser>('/auth/me'),
  logout: () => http.post<null>('/auth/logout'),
  sendSmsCode: (phone: string, scene: 'register' | 'reset_password' = 'register') =>
    http.post<{ sent: boolean; code?: string; message: string }>('/auth/sms/send', { phone, scene }),
  register: (phone: string, code: string, password: string) =>
    http.post<LoginResult>('/auth/register', { phone, code, password }),
  changePassword: (oldPassword: string, newPassword: string) =>
    http.post<null>('/auth/change-password', { old_password: oldPassword, new_password: newPassword }),
  resetPassword: (userId: number) =>
    http.post<{ temp_password: string }>('/auth/reset-password', { user_id: userId }),
  forgotPassword: (phone: string, code: string, newPassword: string) =>
    http.post<null>('/auth/forgot-password', { phone, code, new_password: newPassword }),
}

export const usersApi = {
  list: (params?: Record<string, unknown>) =>
    http.get<{ items: unknown[]; total: number }>('/users', params),
  roles: () => http.get<unknown[]>('/users/roles'),
  create: (payload: Record<string, unknown>) => http.post<{ id: number; username: string }>('/users', payload),
  update: (userId: number, payload: Record<string, unknown>) =>
    http.put<{ id: number }>(`/users/${userId}`, payload),
  disable: (userId: number) => http.post<null>(`/users/${userId}/disable`),
  enable: (userId: number) => http.post<null>(`/users/${userId}/enable`),
  unlock: (userId: number) => http.post<null>(`/users/${userId}/unlock`),
}

export const aiApi = {
  agents: () => http.get<AgentSpec[]>('/ai/agents'),
  runAgent: (key: string, payload: Record<string, unknown>) =>
    http.post<AgentRun>(`/ai/agents/${key}/run`, { payload }),
  runs: (params?: Record<string, unknown>) => http.get<{ items: AgentRun[]; total: number }>('/ai/runs', params),
  run: (id: number) => http.get<AgentRun>(`/ai/runs/${id}`),
  skills: () => http.get<SkillDef[]>('/ai/skills'),
  runSkill: (name: string, args: Record<string, unknown>) =>
    http.post<Record<string, unknown>>(`/ai/skills/${name}/run`, args),
  flows: () => http.get<SkillFlowRun[]>('/ai/flows'),
  flowRuns: () => http.get<SkillFlowRun[]>('/ai/flows/runs'),
  runFlow: (id: number) => http.post<SkillFlowRun>(`/ai/flows/${id}/run`),
  saveFlow: (body: unknown) => http.post<unknown>('/ai/flows', body),
  models: () => http.get<ModelConfig[]>('/ai/models'),
  saveModel: (body: unknown) => http.post<ModelConfig>('/ai/models', body),
  prompts: () => http.get<PromptTemplate[]>('/ai/prompts'),
  savePrompt: (body: unknown) => http.post<PromptTemplate>('/ai/prompts', body),
  apps: () => http.get<unknown[]>('/ai/apps'),
  logs: (params?: Record<string, unknown>) => http.get<{ items: AiCallLog[]; total: number }>('/ai/logs', params),
  stats: () => http.get<AiStats>('/ai/stats'),
}

export const opsApi = {
  logs: (params?: Record<string, unknown>) => http.get<{ items: unknown[]; total: number }>('/ops/logs', params),
  audits: (params?: Record<string, unknown>) => http.get<{ items: AuditLog[]; total: number }>('/ops/audits', params),
  notifications: () => http.get<unknown[]>('/ops/notifications'),
  system: () => http.get<Record<string, unknown>>('/ops/system'),
  readNotification: (id: number | string) => http.post<{ id: number; is_read: boolean }>(`/ops/notifications/${id}/read`),
}
