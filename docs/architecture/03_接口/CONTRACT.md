# 接口与设计契约（各模块共同遵守）

> 本文件由 Lead 维护，是前端 / 后端 / AI 中台三方的唯一接口事实来源。
> 任何一方改动契约，必须同步更新本文件并通知 Lead。

## 1. 通用约定

- 所有接口前缀：`/api/v1`
- 认证：`Authorization: Bearer <JWT>`，登录接口除外
- 统一返回包（`backend/app/core/response.py::ok`）：
  ```json
  { "code": 0, "message": "success", "data": <any>, "traceId": "…", "timestamp": 1710000000000 }
  ```
- 失败：HTTP 状态码语义化，body 仍为同一结构，`code` 为业务错误码（非 0）。
- 分页：`data = { "items": [...], "total": 128, "page": 1, "page_size": 20 }`
- 分页入参：`?page=1&page_size=20`（page 从 1 开始）
- 时间：ISO8601 字符串 `2026-10-19T19:38:16+08:00`
- 枚举一律英文字符串常量，前端负责中文映射。
- SSE：`text/event-stream`，事件行 `data: {json}\n\n`，`json.type ∈ start|node|token|citation|chart|end|error`

## 2. 认证与用户 `/auth`, `/users`

| 方法 | 路径 | 说明 | 入参 | 返回 data |
|---|---|---|---|---|
| POST | `/auth/login` | 登录（username 支持用户名或手机号） | `{username,password}` | `{access_token,token_type,expires_in,user:{id,username,name,role,role_name,dept_name,avatar,perms:[…],must_change_password}}` |
| POST | `/auth/logout` | 登出 | – | `null` |
| GET | `/auth/me` | 当前用户 | – | 同上 user |
| POST | `/auth/sms/send` | 发送短信验证码（开发环境响应带回 code） | `{phone,scene:"register"\|"reset_password"}` | `{sent,code?,message}` |
| POST | `/auth/register` | 手机号注册/激活并设置密码（已存在则激活预创建账号） | `{phone,code,password}` | 同 login |
| POST | `/auth/change-password` | 修改本人密码（需登录） | `{old_password,new_password}` | `null` |
| POST | `/auth/reset-password` | 管理员重置用户密码为随机临时密码（需 ai:admin） | `{user_id}` | `{temp_password}` |
| GET | `/users` | 用户列表 | `?page&page_size&keyword&role` | 分页 user |
| POST | `/users` | 管理员预创建用户（无密码，待员工手机号激活） | `{phone,real_name,role,email?,dept_id?,position_id?}` | `{id,username}` |
| GET | `/users/roles` | 角色列表 | – | `[{id,code,name,description,perm_count}]` |
| GET | `/users/permissions` | 权限点 | – | `[{id,code,name,module}]` |

## 3. 人才档案 `/talents`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/talents` | 列表 `?page&page_size&keyword&dept_id&level&education&status&sort` |
| GET | `/talents/{id}` | 详情（含画像维度、标签、履历、测评摘要、培训摘要） |
| POST | `/talents` | 新建 |
| PUT | `/talents/{id}` | 更新 |
| DELETE | `/talents/{id}` | 软删除 |
| GET | `/talents/{id}/profile` | 数字画像：`{radar:[{dim,score,benchmark}], tags:[…], potential, level, highlights:[…], risks:[…]}` |
| POST | `/talents/{id}/profile/refresh` | 重新生成画像（调 talent_parse Agent） |
| POST | `/talents/import` | 批量导入简历（multipart，多文件；单次最多 `RESUME_IMPORT_BATCH_MAX` 份，默认 20）→ 逐份解析入库 |
| POST | `/talents/parse` | 单份简历文本解析（调 Agent，返回结构化字段 + AI 标签 + 查重结果） |
| GET | `/talents/{id}/qa` | 单档案 RAG 问答 `?question=` |
| GET | `/talents/duplicates` | 重复档案检测结果 |
| POST | `/talents/merge` | 合并重复档案 `{keep_id, drop_ids:[…]}` |
| POST | `/talents/search/semantic` | 语义检索 `{query, top_k}` |

## 4. AI 测评 `/assessments`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/assessments` | 试卷/测评活动列表 |
| GET | `/assessments/{id}` | 试卷详情（含题目，答题时不返回答案） |
| POST | `/assessments/{id}/generate` | 千人千卷：按 `{talent_id, position_level, focus}` 生成个性化试卷（assessment_agent） |
| POST | `/assessments/tasks` | 下发测评 `{assessment_id, talent_ids:[…], deadline}` |
| GET | `/assessments/tasks` | 测评任务列表 `?status&talent_id` |
| POST | `/assessments/tasks/{id}/submit` | 提交作答 `{answers:[{question_id,answer}]}` → 返回成绩 |
| GET | `/assessments/tasks/{id}/report` | 能力研判报告（雷达、短板、建议） |
| POST | `/assessments/tasks/{id}/agent-run` | 触发测评 Agent 全流程（SSE） |

## 5. 岗位匹配 `/matches`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/matches/jobs` | 岗位需求列表 |
| POST | `/matches/jobs` | 新建岗位需求（可带 JD 文本自动解析；可带 `match_rules` 保存人工确认过的规则） |
| PUT | `/matches/jobs/{id}` | 更新岗位需求（含匹配规则 match_rules，人工改过的权重来源记 manual） |
| POST | `/matches/jobs/parse` | 解析 JD 文本（不落库，保存前确认规则用）`{jd_text, title}` |
| POST | `/matches/jobs/parse-doc` | 上传 JD 文档解析（pdf/docx/txt/md，不落库，保存前确认规则用） |
| POST | `/matches/jobs/{id}/parse` | AI 结构化解析岗位说明书 |
| POST | `/matches/run` | 发起匹配 `{job_id, top_k, hard_filters:{…}}` → `{task_id}` |
| GET | `/matches/tasks/{id}` | 匹配结果 `{job, candidates:[{talent_id,name,dept,score,radar:[…],reasons:[…],gaps:[…],dimensions:[{key,label,score,weight}]}], summary}` |
| GET | `/matches/gap-warning` | 岗位空缺/梯队断层预警 `[{position,dept,current,required,gap,risk_level,suggestion}]` |

## 6. 智能培训 `/training`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/training/courses` | 课程列表 |
| GET | `/training/plans` | 学习计划列表 |
| POST | `/training/plans/generate` | 为人才生成个性化培训方案 `{talent_id, focus?}` |
| GET | `/training/plans/{id}` | 计划详情（任务、课程、节点、进度） |
| GET | `/training/records` | 学习记录/进度 |
| POST | `/training/records` | 上报学习进度 `{plan_task_id, progress, duration_min}` |
| GET | `/training/growth/{talent_id}` | 成长轨迹（能力提升趋势时序） |

## 7. 知识库与 RAG 问答 `/knowledge`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/knowledge/bases` | 知识库列表 |
| POST | `/knowledge/bases` | 新建知识库 |
| GET | `/knowledge/docs` | 文档列表 `?kb_id` |
| POST | `/knowledge/docs/upload` | 上传文档（multipart）→ 自动解析切片入库 |
| DELETE | `/knowledge/docs/{id}` | 删除 |
| POST | `/knowledge/query` | RAG 问答 `{question, kb_ids, session_id, stream?}`；stream=false 返回 `{answer, citations:[{doc_id,doc_title,chunk_text,score,page}], latency_ms, mode, session_id}` |
| GET | `/knowledge/query/stream` | SSE 流式问答（同上参数走 query string） |
| POST | `/knowledge/query/stream` | SSE 流式问答（JSON body：`{question, kb_ids, session_id}`；前端 streamSSE 走这条，GET 版保留给外部调用方） |
| GET | `/knowledge/sessions` | 会话列表 |
| GET | `/knowledge/sessions/{id}` | 会话消息与引用 |

## 8. 数据决策（NL2SQL）`/analytics`

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/analytics/query` | 自然语言问数 `{question, session_id?}` → `{data:[…], columns:[{key,label,type}], chart:{type,x,y,series,title,unit}, sql_preview, insight, suggestions:[…], latency_ms, mode}` |
| GET | `/analytics/examples` | 示例问句（前端做快捷输入） |
| POST | `/analytics/report` | 生成报告 `{question|report_type, format:"docx"|"pdf"}` → `{file_id, filename, download_url}` |
| GET | `/analytics/reports` | 报告列表（ExportJob） |
| GET | `/analytics/overview` | 首页总览 KPI（人才总数/本月新增/测评完成率/培训完成率/匹配成功率/风险预警数 + 趋势） |
| GET | `/analytics/download/{file_id}` | 下载导出文件 |

## 9. AI 中台与 Agent `/ai`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/ai/agents` | Agent 清单 `[{key,name,description,status,nodes:[{key,name}]}]` |
| POST | `/ai/agents/{key}/run` | 运行 Agent（非流式）`{payload}` → `{run_id, status, output, steps:[{node,name,status,duration_ms,summary}], duration_ms}` |
| GET | `/ai/agents/{key}/stream` | SSE 运行（query 带 payload JSON） |
| GET | `/ai/runs` | Agent 运行记录列表 |
| GET | `/ai/runs/{id}` | 运行详情（节点轨迹、耗时、状态） |
| GET | `/ai/skills` | Skills 清单 `[{name,title,category,description,inputs,outputs,enabled}]` |
| POST | `/ai/skills/{name}/run` | 单技能执行 |
| GET | `/ai/flows` | 技能编排流程列表 |
| POST | `/ai/flows` | 保存流程（节点 + 连线 + 触发方式） |
| POST | `/ai/flows/{id}/run` | 运行编排流程 → 运行轨迹 |
| GET | `/ai/flows/runs` | 编排运行记录 |
| GET | `/ai/models` | 模型接入配置 |
| POST | `/ai/models` | 新增/更新模型 |
| GET | `/ai/prompts` | Prompt 模板列表 |
| POST | `/ai/prompts` | 新增/更新 Prompt（含版本） |
| GET | `/ai/apps` | Dify 应用清单 |
| POST | `/ai/apps` | 发布应用 |
| GET | `/ai/logs` | AI 调用日志 `?page&page_size&scene&status` |
| GET | `/ai/stats` | 中台统计 `{total_calls, success_rate, avg_latency_ms, tokens, by_scene:[{scene,count,avg_latency}], by_day:[{date,count}]}` |

## 10. 运维 `/ops`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/ops/logs` | 操作日志 |
| GET | `/ops/notifications` | 我的消息通知 |
| POST | `/ops/notifications/{id}/read` | 已读 |
| GET | `/ops/system` | 系统配置与健康检查 `{db, vector, cache, llm, version, uptime_s}` |

---

## 11. 前端设计系统（framed-sheet 风格，务必遵守）

```css
:root{
  --ground:#f9fbfc; --surface:#fff; --raised:#f4f6f8; --active:#ebedee;
  --border:#e8eaec; --rule:#f0f1f2; --control:#cdced1;
  --text:#131416; --muted:#5d5f60;
  --accent:#1b6c80; --positive:#1e7b4f; --negative:#c4242a; --warning:#92400e;
  --chart-1:#1b6c80; --chart-2:#2f70bb; --chart-3:#a86f0c;
  --pill-positive-bg:#dcfae5; --pill-positive-ink:#04250e;
  --pill-negative-bg:#ffedea; --pill-negative-ink:#831c1e;
  --pill-warning-bg:#fffbeb; --pill-warning-ink:#92400e;
  --pill-neutral-bg:#ebedee; --pill-neutral-ink:#353736;
  --radius-card:8px; --radius-control:6px; --radius-sheet:16px;
  --sheet-inset:8px; --row-height:48px; --sidebar-width:228px;
  --gap:24px; --pad:24px; --control-height:32px;
  --fs-title:22px; --fs-section:16px; --fs-kpi:28px; --fs-body:14px; --fs-small:12px;
}
```

- 外壳：**着色 L 形框**（侧栏 + 48px 顶栏同底色、之间无线）+ **白色纸张**（右/下内缩 8px、16px 圆角、1px `--border` 边、**无阴影**）。
- 字体：`"IBM Plex Sans", "Noto Sans SC", "Microsoft YaHei", system-ui, sans-serif`；
  等宽仅用于 ID / 版本号：`"IBM Plex Mono", "Cascadia Mono", monospace`。**使用本地字体栈，禁止外链 Google Fonts（本环境无外网）。**
- 所有数字用 `font-variant-numeric: tabular-nums`，表格数字列右对齐。
- 禁止：渐变、发光、玻璃拟态、彩色圆圈图标、KPI 迷你走势线、斑马纹表格、emoji、卡片阴影。
- 当前导航项：中性灰胶囊（`--active`），不做彩色左条。
- 一屏一个填充主按钮（近黑 `#1d1f20` 或 `--accent`），其余描边或文字按钮。
- 图表：ECharts，单图一个系列，网格线 3-5 条淡横向线，无 y 轴线，轴文字 11-12px 灰。

## 12. 前端路由（React Router）

```
/login
/                       总览 Dashboard
/talents               人才档案列表
/talents/:id           人才数字画像
/talents/import        简历批量导入（AI 解析）
/assessments           AI 测评中心
/assessments/:taskId   测评作答/报告
/matches               岗位人才匹配
/matches/:taskId       匹配结果（可解释）
/training              智能培训
/training/plans/:id    学习计划详情
/knowledge             RAG 知识库问答
/analytics             自然语言数据决策
/agents                AI Agent 运行中心
/skills                Skills 技能编排
/platform              Dify 中台管控台（模型/Prompt/应用/日志）
/ops                   系统运维与日志
```

## 13. 演示账号

| 用户名 | 密码 | 角色 |
|---|---|---|
| admin | Admin@2026 | 系统管理员 |
| hr | Hr@2026 | HR 专员 |
| manager | Manager@2026 | 部门管理者 |
| employee | Employee@2026 | 普通员工 |
