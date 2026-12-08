# 权限与数据范围设计（v3）

> 版本：2026-10-20 · v3 按产品定位收敛员工端 · 落地状态：五套测试全通过
> 相关：[开发过程问题与改进记录](../../99_附录_原始归档/开发过程问题与改进记录.md)

## 〇、产品定位（v3 的决定）

**平台是「HR 与管理者的人才工作台」，不是员工自助门户。**

| 角色 | 定位 |
|---|---|
| **hr** | **主要使用者** —— 全业务、全公司数据 |
| **manager** | 管兵（本部门可写）+ 跨部门找人（人才池） |
| **hrbp** | 限本部门的人员管理（业务权同 hr） |
| **admin** | 系统 + AI 治理，不碰业务 |
| **employee** | **最小入口** —— 只做答题、学课、查制度、看自己 |

### 员工端为什么保留（而不是砍掉）

若员工完全不登录，159 个测评任务、795 份答卷、159 条学习记录**无人产生**。测评必须本人作答才有意义，故保留一个极窄入口：

| 保留 | 砍掉 |
|---|---|
| 答题 / 提交答卷 | `org:read`（看组织架构） |
| 学课 / 上报进度 | `report:read`（只能看自己报表，价值为零） |
| 查制度（问 AI） | 跨部门人才池 |
| 看自己的档案/测评/学习 | 问数、组织管理 |

**取舍说明**：`kb:read` + `ai:use` 保留 —— 查制度是高频真实需求，且只读、无越权风险。若贵司认为"问制度找 HR 即可"，可再砍掉这两项，员工端只剩 3 项。

---

## 一、为什么要改（v1 的业务问题）

v1 按「HR 是业务唯一执行者」设计，实测后发现 4 个与真实业务冲突的硬伤：

| # | 业务场景 | v1 的问题 |
|---|---|---|
| 1 | 新员工入职，manager 要补岗位信息、发起转正评估、给下属安排培训 | **manager 一项都做不到**，全要找 HR；而 line manager 才是团队人事第一责任人 |
| 2 | 关键岗位招聘、继任盘点要跨部门找人 | `data_scope=dept` 把 manager 锁在本部门，只能去问 HR「你们那儿有没有人」 |
| 3 | HR 休假期间需紧急处理；admin 误配后无人能恢复 | 取消超管后**没有任何兜底**，且误配无备份可恢复 |
| 4 | 多人共用的 HR 专员账号都能改全公司 | 无部门边界，误操作与离职交接风险高；也支持不了「HRBP 只管对接部门」 |

另有一处：`employee` 的 `report:read` 只能看自己报表，业务价值为零；而「看自己的晋升通道」这个真实需求反而没有。

## 二、v2 权限矩阵

| 权限点 | admin | hr | hrbp | manager | employee |
|---|:---:|:---:|:---:|:---:|:---:|
| **系统治理** ||||
| `system:config` 系统配置 | ✅ | — | — | — | — |
| `system:breakglass` 应急治理 | ✅ | — | — | — | — |
| `system:log` 操作日志 | ✅ | ✅ | ✅ | — | — |
| `ai:admin` 模型/Prompt/应用 | ✅ | — | — | — | — |
| **AI 能力** ||||
| `ai:use` 使用 AI | — | ✅ | ✅ | ✅ | ✅ |
| `data:query` 自然语言问数 | — | ✅ | ✅ | — | — |
| **人才** ||||
| `talent:read` 看档案 | ✅ | ✅ | ✅ | ✅ | ✅ |
| `talent:write` 维护档案 | — | ✅ | ✅ | **✅** | — |
| `talent:manage` 删除/合并 | — | ✅ | ✅ | — | — |
| `talent:export` 导出 | — | ✅ | ✅ | — | — |
| `talent:pool_read` **人才池（脱敏）** | — | ✅ | ✅ | **✅** | — |
| **测评 / 匹配 / 培训** ||||
| `assess:read` | — | ✅ | ✅ | ✅ | ✅ |
| `assess:manage` 组卷/下发 | — | ✅ | ✅ | **✅** | — |
| `match:read` | — | ✅ | ✅ | ✅ | — |
| `match:manage` | — | ✅ | ✅ | — | — |
| `train:read` | — | ✅ | ✅ | ✅ | ✅ |
| `train:manage` 指派课程 | — | ✅ | ✅ | **✅** | — |
| **知识库** ||||
| `kb:read` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `kb:manage` | — | ✅ | ✅ | — | — |
| **组织 / 报表** ||||
| `org:read` 看架构与晋升通道 | ✅ | ✅ | ✅ | ✅ | — |
| `org:manage` 维护组织 | — | ✅ | ✅ | — | — |
| `report:read` | — | ✅ | ✅ | ✅ | — |
| `report:export` | — | ✅ | ✅ | — | — |

**计数**：admin 7 · hr 20 · hrbp 20 · manager 12 · employee 5

### 员工端 v3（5 项）

| 权限 | 用途 |
|---|---|
| `talent:read` | 看自己的档案（`data_scope=self` 只返回 1 条） |
| `assess:read` | 看自己的测评任务、提交答卷、看报告 |
| `train:read` | 看自己的学习任务、上报进度 |
| `kb:read` | 查制度（知识库问答） |
| `ai:use` | 用 AI 问答 |

## 三、数据范围（第二道闸）

| 角色 | data_scope | 生效逻辑 | 实测可见人才 |
|---|---|---|---|
| admin | `all` | 不加过滤 | 51（在职） |
| hr | `all` | 不加过滤 | 51 |
| **hrbp** | **`dept`** | 限所对接部门 | 8（人力资源部） |
| **manager** | **`dept`** | 限本部门 | 8（数字化转型部） |
| employee | `self` | 仅本人档案 | 1 |

**关联字段**：用户↔人才的关联在 `User.employee_id`；`scope.py` 的 `employee_id_column` 传的是**人才表主键**（`Employee.id`）。

## 四、四项修订的落地方式

### 1. manager 能管兵

新增 `talent:write` / `assess:manage` / `train:manage`，**全部受 `data_scope=dept` 限制**。

实测：
- ✅ 更新本部门人才画像 200
- ✅ 改跨部门人才 403

### 2. 人才池（跨部门只读 · 脱敏）

新端点 `GET /api/v1/talents/pool`（+ `/pool/{id}`），权限 `talent:pool_read`。

| 保留（找人决策必需） | 脱敏（刻意屏蔽） |
|---|---|
| 姓名、工号、性别、年龄 | 薪资 |
| 部门、岗位、职级 | 绩效等级 |
| 学历、院校、专业 | 潜力评级、九宫格 |
| 工作年限、入职日期 | 人才标签 |
| 技能列表、是否关键人才 | 手机、邮箱 |

**设计要点**：它**绕过 `data_scope` 但严格脱敏**，不是 `data_scope` 的旁路 —— 只暴露「决定要不要找这个人」的信息，不暴露「这个人值多少、绩效如何」。

实测：manager 看到 51 人 / 8 个部门（vs 本部门 8 人），敏感字段均为 `None`。

### 3. break-glass 应急机制

```
python scripts/breakglass.py status
python scripts/breakglass.py enable --reason "误删Prompt需恢复" --by "张运维"
python scripts/breakglass.py disable
```

- `emergency` 账号（`Emergency@2026`）**默认 `disabled`，无法登录**
- 启用需提供 `--reason`，状态存 `system_configs`，**有效期 4 小时**
- 启用/停用都写 `operation_logs`（谁、何时、为什么）
- 实测：默认状态下登录返回 403

### 4. hrbp 角色

业务权限与 hr 完全相同，但 `data_scope=dept`，支持「HRBP 只管对接部门」的分工。

演示账号：`hrbp` / `Hrbp@2026`（周敏，人力资源部）

### 5. employee 调整（v3 收敛）

- 去掉 `report:read`（只能看自己报表，价值为零）
- 去掉 `org:read`（看组织架构属管理诉求，员工不需要）
- 保留 `kb:read` + `ai:use`（查制度是高频真实需求，只读无风险）

实测员工端边界：

```
OK  看自己的档案 / 测评任务 / 学习计划
OK  问 AI 查制度（返回 1 条引用）
BLK 组织架构 / 岗位列表 / 用户列表 / 人才池 / 问数
```

### 6. 归属校验（v3 补齐）

- `POST /assessments/tasks/{id}/submit` —— 只能提交自己的任务（hr/admin 可代提交）
- `POST /training/records` —— 只能上报自己的学习任务

## 六、知识库数据的来源与上传

**答案来自数据库 + 向量库，不是模型现场编的。**

```
你提问
  ↓ ① 语义向量检索（120 个 512 维向量）
  ↓ ② 中文关键词检索（IDF 加权）
  ↓ ③ 两道门控：≥3 个有效命中 + 位置连续
  ↓ ④ 用命中的切片原文组织回答，逐条标注 [1][2]
  ↓ ⑤ 右侧「引用来源」显示切片原文 + 相似度
```

**初始知识从哪来**：启动时从 `data/seed_docs/` 灌入（制度 12 篇、岗位说明书 12 篇、培训讲义 4 篇），切片 118 片。**不是实时连库生成。**

**运行时如何新增**（需 `kb:manage`，仅 admin / hr / hrbp）：

1. 「知识库问答」页 → 中栏「文档管理」→ 选择知识库
2. 「上传文档」支持 `.md / .txt / .docx / .pdf / .xlsx`（可多选）
3. 系统自动解析 → 切片 → 向量化 → 入库
4. 「保存参数并重建索引」调整 `chunk_size / overlap / top_k / score_threshold / retrieval_mode`
5. 同 `doc_code` 文档再次上传自动升版（V1.0 → V2.0），旧版 `is_latest=false`
6. 每篇文档可查看版本链、可删除

详见 [CORPUS.md](../01_架构/CORPUS.md)。

## 五、五道防护

| 层 | 机制 | 代码位置 |
|---|---|---|
| 功能权限 | `require_perm("xxx")` 依赖注入 | 各 `api/v1/*.py` |
| 数据范围 | `apply_scope()` 转 SQL 条件 | `app/core/scope.py` |
| 人才池 | 独立端点 + 字段脱敏 | `api/v1/talents.py` |
| 归属校验 | `_get_employee(db, id, user)` | 同上 |
| 应急治理 | break-glass 账号 + 审计 | `scripts/breakglass.py` |

**Agent 运行按类型鉴权**（`ai.py: AGENT_PERMS`）：`talent_parse`→`talent:manage`、`assessment`→`assess:manage`、`match`→`match:manage`、`training`→`train:manage`、`decision`→`data:query`。

## 六、验收

```bash
cd backend
python scripts/verify_permissions_v2.py     # 20 项：v2 四项修订
python scripts/verify_permissions.py        # 18 项：v1 边界（仍应全过）
python scripts/smoke_api.py                 # 42 项：全功能
python scripts/verify_corpus_and_kb.py      # 14 项：语料与知识库
python tests/test_rag_relevance.py          # 14 项：RAG 防幻觉
```

## 七、变更影响

- **manager 登录后**会多出「维护档案 / 发起测评 / 指派培训 / 人才池」入口，但仍改不了跨部门数据
- **admin 登录后**只有系统与 AI 相关按钮，业务按钮全部消失（这是决策1的预期）
- **employee 登录后**「报表」入口消失，新增「组织架构」（可看晋升通道）

## 八、已知取舍与遗留

| 项 | 说明 |
|---|---|
| admin 无应急兜底 | 已加 break-glass，但需手动启用；若贵司要求「无人值守自动恢复」，需另行设计 |
| 人才池脱敏字段固定 | 当前按「找人决策」场景硬编码，若要支持「继任盘点」场景需返回潜力/绩效，需另行评估 |
| hrbp 未绑定部门分组 | 当前一个 hrbp 账号对一个部门，多部门 BP 需建多个账号 |
| 导出与通知未校验归属 | `download/{file_id}`、通知已读接口，建议下轮补 |