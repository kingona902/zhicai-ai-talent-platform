/** 全局类型定义（与后端 schemas 对应） */

export interface PageResult<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface CurrentUser {
  id: number
  username: string
  name: string
  role: string
  role_name: string
  dept_id?: number
  dept_name?: string
  avatar?: string
  perms: string[]
  must_change_password?: boolean
}

export interface LoginResult {
  access_token: string
  token_type: string
  expires_in: number
  user: CurrentUser
}

/* ---------------- 组织架构 ---------------- */
export interface Department {
  id: number
  code: string
  name: string
  short_name?: string
  parent_id?: number | null
  level?: number
  dept_type?: string
  leader_id?: number | null
  leader_name?: string
  headcount?: number
  staff_count?: number
  cost_center?: string
  location?: string
  description?: string
  sort_order?: number
  status?: string
  children?: Department[]
}

export interface Position {
  id: number
  code: string
  name: string
  dept_id?: number | null
  dept_name?: string
  job_family?: string
  job_category?: string
  level_min?: string
  level_max?: string
  headcount?: number
  incumbent_count?: number
  education_min?: string
  experience_min?: number
  is_key_position?: boolean
}

/* ---------------- 人才档案 ---------------- */
export interface TalentTag {
  id?: number
  name: string
  category: string
  weight?: number
}

export interface Talent {
  id: number
  employee_no: string
  name: string
  gender: string
  age: number
  birth_date?: string
  education: string
  school?: string
  major?: string
  dept_id: number
  dept_name: string
  position_id?: number
  position_name: string
  level: string
  title?: string
  phone?: string
  email?: string
  hire_date: string
  tenure_years: number
  performance: string
  potential: string
  status: string
  skills: string[]
  tags: TalentTag[]
  match_score?: number
  work_years?: number
  company_years?: number
  summary?: string
  updated_at?: string
  created_at?: string
}

export interface ProfileDimension {
  key: string
  label: string
  score: number
  benchmark: number
}

export interface TalentProfile {
  talent_id: number
  name: string
  level: string
  potential: string
  overall_score: number
  radar: ProfileDimension[]
  tags: TalentTag[]
  highlights: string[]
  risks: string[]
  fit_positions: { name: string; score: number }[]
  summary: string
  generated_at: string
}

/* ---------------- 测评 ---------------- */
export interface Assessment {
  id: number
  code: string
  name: string
  category: string
  level: string
  question_count: number
  duration_min: number
  description: string
  status: string
}

export interface AssessmentTask {
  id: number
  assessment_id: number
  assessment_name: string
  talent_id: number
  talent_name: string
  dept_name: string
  status: string
  score?: number
  deadline: string
  submitted_at?: string
  created_at: string
}

export interface QuestionOption {
  key: string
  text: string
}

export interface Question {
  id: number
  stem: string
  type: string
  dimension: string
  difficulty: string
  options: QuestionOption[]
}

export interface QuestionReview {
  index: number
  question_id: number
  question_type: string
  stem: string
  dimension: string
  is_correct: boolean | null
  score: number
  full_score: number
  user_answer: string
  correct_answer: string | null
  analysis: string | null
}

export interface AssessmentReport {
  task_id: number
  talent_name: string
  total_score: number
  level: string
  radar: ProfileDimension[]
  strengths: string[]
  weaknesses: string[]
  suggestions: string[]
  summary: string
  question_review?: QuestionReview[]
  followup?: {
    kind: string
    plan_id?: number
    title?: string
    purpose?: string
    reason?: string
    courses?: { title: string; dimension?: string; label?: string }[]
    retest?: string
  } | null
}

/* ---------------- 匹配 ---------------- */
export interface MatchRules {
  hard?: { education_min?: string; experience_min?: number; level?: string }
  must_skills?: string[]
  preferred_skills?: string[]
  dimension_weights?: Record<string, number>
  weight_source?: 'doc' | 'family_default' | 'manual'
  family?: string
  emphasized_dims?: string[]
}

export interface ParsedJob {
  title?: string
  level?: string
  responsibilities?: string[]
  requirements?: string[]
  required_skills?: string[]
  preferred_skills?: string[]
  must_skills?: string[]
  education_min?: string
  experience_min?: number
  competency_model?: Record<string, number>
  match_rules?: MatchRules
  keywords?: string[]
  jd_text?: string
  source_file?: string
  mode?: string
  duration_ms?: number
}

export interface JobRequirement {
  id: number
  code: string
  title: string
  dept_id: number
  dept_name: string
  level: string
  headcount: number
  jd_text: string
  requirements: string[]
  skills: string[]
  status: string
  created_at: string
  preferred_skills?: string[]
  education_min?: string
  experience_min?: number
  job_family?: string
  match_rules?: MatchRules
}

export interface MatchDimension {
  key: string
  label: string
  score: number
  weight: number
  reason?: string
}

export interface MatchCandidate {
  talent_id: number
  name: string
  dept_name: string
  position_name: string
  level: string
  score: number
  dimensions: MatchDimension[]
  reasons: string[]
  gaps: string[]
}

export interface MatchResult {
  task_id: number
  job: JobRequirement
  candidates: MatchCandidate[]
  summary: string
  created_at: string
}

export interface GapWarning {
  position_id: number
  position: string
  dept_name: string
  current: number
  required: number
  gap: number
  risk_level: string
  suggestion: string
}

/* ---------------- 培训 ---------------- */
export interface Course {
  id: number
  code: string
  title: string
  category: string
  level: string
  duration_min: number
  provider: string
  skills: string[]
  description: string
  enrolled?: number
}

export interface LearningTaskItem {
  id: number
  course_id: number
  course_title: string
  status: string
  progress: number
  deadline?: string
  exam_required: boolean
}

export interface LearningPlan {
  id: number
  talent_id: number
  talent_name: string
  dept_name: string
  title: string
  goal: string
  start_date: string
  end_date: string
  status: string
  progress: number
  source?: string
  tasks: LearningTaskItem[]
  gaps: { skill: string; current: number; target: number }[]
}

export interface GrowthPoint {
  period: string
  assessment: number
  training: number
  performance: number
}

/* ---------------- 知识库 ---------------- */
export interface KnowledgeBase {
  id: number
  code: string
  name: string
  description: string
  level: string
  doc_count: number
  chunk_count: number
  updated_at: string
}

export interface KnowledgeDoc {
  id: number
  kb_id: number
  title: string
  filename: string
  file_type: string
  size: number
  chunk_count: number
  status: string
  created_at: string
  /** 制度文号：同文号再次上传会自动升版（版本链） */
  doc_code?: string
  version?: string
  is_latest?: boolean
  effective_date?: string
}

/** 上传/替换文档的返回：升版结果就在这里，前端据此提示「已更新为 V2.0」 */
export interface UploadDocResult {
  id: number
  doc_no?: string
  title?: string
  doc_code?: string
  version?: string
  is_latest?: boolean
  effective_date?: string
  chunk_count?: number
}

export interface Citation {
  index: number
  doc_id: number
  doc_title: string
  chunk_text: string
  score: number
  page?: number
}

export interface RagAnswer {
  session_id: number | string
  answer: string
  citations: Citation[]
  latency_ms: number
  mode: string
  retrieved?: number
}

export interface ChatSession {
  id: number
  title: string
  created_at: string
  message_count: number
}

/* ---------------- NL2SQL 分析 ---------------- */
export interface ChartSpec {
  type: 'bar' | 'line' | 'pie' | 'radar' | 'heatmap'
  x?: string
  y?: string
  series?: string
  title?: string
  unit?: string
  categories?: string[]
}

export interface NLQueryResult {
  question: string
  data: Record<string, unknown>[]
  columns: { key: string; label: string; type: string }[]
  chart: ChartSpec
  sql_preview: string
  insight: string
  suggestions: string[]
  latency_ms: number
  mode: string
}

export interface OverviewData {
  kpis: { key: string; label: string; value: number; unit?: string; delta?: number; delta_label?: string }[]
  talent_by_dept: { name: string; value: number }[]
  level_distribution: { name: string; value: number }[]
  trend: { period: string; assessment: number; training: number; flow: number }[]
  radar: { name: string; value: number }[]
  alerts: { level: string; title: string; detail: string }[]
}

/* ---------------- AI 中台 ---------------- */
export interface AgentNode {
  node_key: string
  name: string
  status: string
  duration_ms?: number
  summary?: string
}

export interface AgentRun {
  run_id: number
  agent_key: string
  agent_name: string
  status: string
  payload?: Record<string, unknown>
  output?: Record<string, unknown>
  steps: AgentNode[]
  duration_ms: number
  created_at: string
}

export interface AgentSpec {
  key: string
  name: string
  description: string
  status: string
  nodes: { key: string; name: string }[]
}

export interface SkillDef {
  name: string
  title: string
  category: string
  description: string
  inputs: { name: string; type: string; required?: boolean; label?: string }[]
  outputs: { name: string; type: string; label?: string }[]
  enabled: boolean
}

export interface SkillFlowRun {
  id: number
  flow_id: number
  flow_name: string
  status: string
  trigger: string
  steps: { name: string; status: string; duration_ms: number; output?: unknown }[]
  started_at: string
}

export interface AiCallLog {
  id: number
  scene: string
  model: string
  status: string
  latency_ms: number
  tokens: number
  created_at: string
  detail?: string
}

export interface AiStats {
  total_calls: number
  success_rate: number
  avg_latency_ms: number
  tokens: number
  by_scene: { scene: string; count: number; avg_latency: number }[]
  by_day: { date: string; count: number }[]
}

export interface PromptTemplate {
  id: number
  key: string
  name: string
  scene: string
  version: number
  content: string
  status: string
  updated_at: string
}

export interface ModelConfig {
  id: number
  name: string
  provider: string
  model: string
  tier: string
  status: string
  is_default: boolean
  endpoint?: string
}

export interface OpsLog {
  id: number
  user: string
  action: string
  module: string
  ip: string
  status: string
  created_at: string
  detail?: string
}

/** 审计日志：数据变更前后快照（谁在什么时候改了哪条数据的哪些字段） */
export interface AuditLog {
  id: number
  audit_no?: string
  operator_name: string
  action: 'create' | 'update' | 'delete' | string
  entity_type: string
  entity_id?: number | null
  entity_name: string
  module: string
  risk_level: 'low' | 'medium' | 'high' | string
  success: boolean
  created_at: string
  before_json?: Record<string, unknown> | null
  after_json?: Record<string, unknown> | null
  diff_json?: Record<string, { before?: unknown; after?: unknown }> | null
}

export interface Notification {
  id: number
  title: string
  content: string
  level: string
  is_read: boolean
  created_at: string
}
