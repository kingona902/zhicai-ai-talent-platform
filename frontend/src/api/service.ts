import { http, streamSSE } from './client'
import type {
  Assessment,
  AssessmentReport,
  AssessmentTask,
  ChatSession,
  Course,
  GapWarning,
  GrowthPoint,
  JobRequirement,
  KnowledgeBase,
  KnowledgeDoc,
  LearningPlan,
  MatchResult,
  NLQueryResult,
  OverviewData,
  PageResult,
  ParsedJob,
  Question,
  RagAnswer,
  Talent,
  TalentProfile,
  UploadDocResult,
  Citation,
  Department,
  Position,
} from '../types'

/* ---------------- 组织架构（部门 / 岗位） ---------------- */
export const orgApi = {
  departments: () => http.get<Department[]>('/users/departments'),
  departmentsTree: (includeDisabled = false) =>
    http.get<Department[]>(`/users/departments/tree${includeDisabled ? '?include_disabled=true' : ''}`),
  createDepartment: (body: Record<string, unknown>) => http.post<Department>('/users/departments', body),
  updateDepartment: (id: number, body: Record<string, unknown>) =>
    http.put<Department>(`/users/departments/${id}`, body),
  removeDepartment: (id: number) => http.del<null>(`/users/departments/${id}`),
  positions: (deptId?: number) =>
    http.get<Position[]>('/users/positions', deptId ? { dept_id: deptId } : undefined),
}

/* ---------------- 人才档案 ---------------- */
export const talentApi = {
  list: (params?: Record<string, unknown>) => http.get<PageResult<Talent>>('/talents', params),
  pool: (params?: Record<string, unknown>) => http.get<PageResult<Talent>>('/talents/pool', params),
  detail: (id: number | string) => http.get<Talent>(`/talents/${id}`),
  profile: (id: number | string) => http.get<TalentProfile>(`/talents/${id}/profile`),
  refreshProfile: (id: number | string) => http.post<TalentProfile>(`/talents/${id}/profile/refresh`),
  create: (body: unknown) => http.post<Talent>('/talents', body),
  update: (id: number | string, body: unknown) => http.put<Talent>(`/talents/${id}`, body),
  remove: (id: number | string) => http.del<null>(`/talents/${id}`),
  parse: (body: { text?: string; filename?: string }) =>
    http.post<Record<string, unknown>>('/talents/parse', body),
  upload: (form: FormData, params?: Record<string, unknown>) =>
    http.upload<Record<string, unknown>>('/talents/import', form, params),
  qa: (id: number | string, question: string) =>
    http.get<{ answer: string; citations: Citation[] }>(`/talents/${id}/qa`, { question }),
  duplicates: () => http.get<unknown[]>('/talents/duplicates'),
  semanticSearch: (query: string, top_k = 10) =>
    http.post<Talent[]>('/talents/search/semantic', { query, top_k }),
}

/* ---------------- 测评 ---------------- */
export const assessmentApi = {
  list: (params?: Record<string, unknown>) => http.get<PageResult<Assessment>>('/assessments', params),
  detail: (id: number | string, taskId?: number | string) =>
    http.get<{ assessment: Assessment; questions: Question[]; paper_id?: number | null }>(
      `/assessments/${id}`,
      taskId ? { task_id: taskId } : undefined,
    ),
  papers: () =>
    http.get<{ name: string; question_count: number; total_score: number }[]>('/assessments/papers'),
  tasks: (params?: Record<string, unknown>) => http.get<PageResult<AssessmentTask>>('/assessments/tasks', params),
  createTasks: (body: unknown) => http.post<AssessmentTask[]>('/assessments/tasks', body),
  submit: (taskId: number | string, answers: unknown) =>
    http.post<{ score: number; correct: number; total: number; followup?: AssessmentReport['followup'] }>(
      `/assessments/tasks/${taskId}/submit`,
      { answers },
    ),
  report: (taskId: number | string) => http.get<AssessmentReport>(`/assessments/tasks/${taskId}/report`),
  generate: (id: number | string, body: unknown) =>
    http.post<Record<string, unknown>>(`/assessments/${id}/generate`, body),
  importQuestions: (form: FormData) =>
    http.upload<{
      filename: string
      engine: string
      status: 'created' | 'partial' | 'duplicate'
      extracted: number
      imported: number
      skipped: number
      no_answer: number
      hints: string[]
      questions: {
        id: number
        code: string
        question_type: string
        dimension: string
        difficulty: string
        stem: string
        score: number
      }[]
    }>('/assessments/import', form),
}

/* ---------------- 匹配 ---------------- */
export const matchApi = {
  jobs: (params?: Record<string, unknown>) => http.get<PageResult<JobRequirement>>('/matches/jobs', params),
  createJob: (body: unknown) => http.post<JobRequirement>('/matches/jobs', body),
  updateJob: (id: number | string, body: unknown) => http.put<JobRequirement>(`/matches/jobs/${id}`, body),
  parseJob: (id: number | string) => http.post<JobRequirement>(`/matches/jobs/${id}/parse`),
  // 保存前确认用：解析 JD 文本 / 上传 JD 文档，都不落库
  parseText: (body: { jd_text: string; title?: string }) =>
    http.post<ParsedJob>('/matches/jobs/parse', body),
  parseDoc: (form: FormData) =>
    http.upload<ParsedJob>('/matches/jobs/parse-doc', form),
  run: (body: unknown) => http.post<{ task_id: number }>('/matches/run', body),
  task: (id: number | string) => http.get<MatchResult>(`/matches/tasks/${id}`),
  gapWarning: () => http.get<GapWarning[]>('/matches/gap-warning'),
}

/* ---------------- 培训 ---------------- */
export const trainingApi = {
  courses: (params?: Record<string, unknown>) => http.get<PageResult<Course>>('/training/courses', params),
  course: (id: number | string) =>
    http.get<{
      id: number
      title: string
      subtitle: string
      objective: string
      description: string
      lecturer: string
      duration_minutes: number
      chapters: {
        id: number
        title: string
        sort_order: number
        duration_minutes: number
        resource_type: string
        resource_url: string
        content: string
      }[]
    }>(`/training/courses/${id}`),
  plans: (params?: Record<string, unknown>) => http.get<PageResult<LearningPlan>>('/training/plans', params),
  plan: (id: number | string) => http.get<LearningPlan>(`/training/plans/${id}`),
  generatePlan: (body: unknown) => http.post<LearningPlan>('/training/plans/generate', body),
  createCourse: (form: FormData) =>
    http.upload<{
      id: number
      code: string
      title: string
      chapter_count: number
      chapters: string[]
      source: string
    }>('/training/courses', form),
  createPlan: (body: unknown) => http.post<LearningPlan[]>('/training/plans', body),
  records: (params?: Record<string, unknown>) => http.get<PageResult<unknown>>('/training/records', params),
  reportProgress: (body: unknown) => http.post<unknown>('/training/records', body),
  growth: (talentId: number | string) => http.get<GrowthPoint[]>(`/training/growth/${talentId}`),
}

/* ---------------- 知识库 ---------------- */
export const knowledgeApi = {
  bases: () => http.get<KnowledgeBase[]>('/knowledge/bases'),
  createBase: (body: unknown) => http.post<KnowledgeBase>('/knowledge/bases', body),
  docs: (params?: Record<string, unknown>) => http.get<PageResult<KnowledgeDoc>>('/knowledge/docs', params),
  upload: (form: FormData) => http.upload<UploadDocResult>('/knowledge/docs/upload', form),
  removeDoc: (id: number | string) => http.del<null>(`/knowledge/docs/${id}`),
  docVersions: (id: number | string) =>
    http.get<
      {
        id: number
        title: string
        version: string
        is_latest: boolean
        effective_date?: string
        chunk_count: number
      }[]
    >(`/knowledge/docs/${id}/versions`),
  tuneKb: (kbId: number | string, body: Record<string, unknown>) =>
    http.post<Record<string, unknown>>(`/knowledge/bases/${kbId}/tuning`, body),
  reindexKb: (kbId: number | string) =>
    http.post<Record<string, unknown>>(`/knowledge/bases/${kbId}/reindex`),
  query: (body: { question: string; kb_ids?: number[]; session_id?: number | string }) =>
    http.post<RagAnswer>('/knowledge/query', body),
  sessions: () => http.get<ChatSession[]>('/knowledge/sessions'),
  session: (id: number | string) => http.get<Record<string, unknown>>(`/knowledge/sessions/${id}`),
  stream: (
    body: { question: string; kb_ids?: number[]; session_id?: number | string },
    onEvent: (e: Record<string, unknown>) => void,
    signal?: AbortSignal,
  ) => streamSSE('/knowledge/query/stream', body, onEvent, signal),
}

/* ---------------- NL2SQL 分析 ---------------- */
export const analyticsApi = {
  query: (question: string, session_id?: number | string) =>
    http.post<NLQueryResult>('/analytics/query', { question, session_id }),
  examples: () => http.get<string[]>('/analytics/examples'),
  overview: () => http.get<OverviewData>('/analytics/overview'),
  report: (body: { question?: string; report_type?: string; format?: 'docx' | 'pdf' }) =>
    http.post<{ file_id: string; filename: string; download_url: string }>('/analytics/report', body),
  reports: () => http.get<unknown[]>('/analytics/reports'),
  downloadUrl: (fileId: string) => `/api/v1/analytics/download/${fileId}`,
}
