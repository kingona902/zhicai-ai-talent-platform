# 简历解析与文档解析（A + C + B 三方案）

> 决策：2026-10-20（用户拍板 A+C+B）
> 问题：原 talent_parse Agent 只认「姓名：张三」这类格式化简历，
> 遇到真实自由文本（如「张明 男｜23岁」）解析结果全空。

## 一、三方案是什么

| 方案 | 技术 | 作用 | 状态 |
|---|---|---|---|
| **A** | 真实 LLM（OpenAI 兼容接口） | 理解自由文本、从项目描述推断技能 | 待配置（环境变量） |
| **C** | MinerU | PDF / 扫描件版面解析成结构化 Markdown | 待配置（环境变量） |
| **B** | 强化规则引擎 | 无 LLM 时兜底，覆盖常见非结构化写法 | ✅ 已完成（18/18 测试） |

**三层关系**：A 最优 → C 解决文件类 → B 保证离线可用。

```
上传简历 / 制度文件
    ├─ PDF / 图片 ──→ MinerU（C）── 成功 ──→ 结构化 Markdown
    │                    └─ 失败/未配置 ──→ 本地兜底抽取
    ├─ docx / txt / md ──→ 本地解析
    ↓
文本清洗（B：去 markdown / 符号噪声）
    ↓
字段抽取 ──→ LLM（A，配了就走）── 失败/未配置 ──→ 强化规则（B）
    ↓
技能识别 → 标签生成 → 九维画像 → 向量查重 → 结构化结果
```

## 二、方案 A：接入真实 LLM

### 配置（改 `backend/.env` 或系统环境变量）

```bash
# LLM（必填 base_url 与 api_key）
LLM_PROVIDER=openai              # openai / deepseek / ollama / local
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_API_KEY=sk-xxxxxxxx
LLM_MODEL=deepseek-chat
LLM_TEMPERATURE=0.3
LLM_MAX_TOKENS=2048
LLM_TIMEOUT=60
LLM_MAX_RETRIES=2

# Embedding（可选，留空则复用 LLM_BASE_URL；都不配则用本地哈希向量）
EMBEDDING_PROVIDER=openai
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_API_KEY=sk-xxxxxxxx
EMBEDDING_DIM=1536
```

**任何 OpenAI 兼容接口都行**：DeepSeek、通义千问、智谱 GLM、Kimi、本地 vLLM/Ollama。

### 生效范围

配置后**全平台 AI 能力自动升级**，不只是简历解析：

| 能力 | 无 LLM 时 | 有 LLM 时 |
|---|---|---|
| 简历字段抽取 | 强化规则（B） | LLM 理解自由文本 |
| 测评报告解读 | 规则模板 | 语义化个性化建议 |
| 匹配原因解释 | 维度得分罗列 | 自然语言解释 |
| 培训方案 | 缺口→课程映射 | 个性化学习路径 |
| 问数解读 | 统计量描述 | 业务洞察与风险提示 |
| RAG 问答 | 切片原文摘录 | 基于原文的综合回答 |

### 降级策略

LLM 调用失败（超时 / 限流 / 5xx）→ 自动重试 2 次 → 仍失败则**静默降级**到规则引擎，
接口照常返回，不报错。每次调用写 `AiCallLog`（模型 / token / 耗时 / 状态）。

## 三、方案 C：接入 MinerU

### 配置

```bash
# 官方云（mineru.net）—— 当前已接通
MINERU_BASE_URL=https://mineru.net/api/v4/extract/task
MINERU_API_KEY=sk-nls...        # MinerU 控制台创建的 token
MINERU_TIMEOUT=300
MINERU_MODEL=vlm                # 或 pipeline

# 自建服务（docker 部署）—— 填自建地址即可，客户端自动切换形态
# MINERU_BASE_URL=http://192.168.1.10:8000
```

### 两种部署形态（自动识别）

客户端按 `MINERU_BASE_URL` 是否包含 `mineru.net` 自动选择链路：

| 形态 | 触发条件 | 流程 |
|---|---|---|
| **官方云** | 主机含 `mineru.net` | batch 三段式：① 申请预签名上传地址 → ② PUT 文件字节 → ③ 轮询 → ④ 下载 zip 取 `full.md` |
| **自建服务** | 其他地址 | 同步 multipart，按 `/file_parse`、`/parse`、`/v1/parse` 顺序探测 |

### 官方云实测结果

```
任务提交 → 轮询 pending → running → done → 下载 zip → 提取 full.md
耗时：约 10-40 秒（受文件大小与网络影响）
产物：51303 字的 Markdown（含标题层级、表格、公式）
```

### 为什么官方云不用同步接口

官方 `/api/v4/extract/task` 要求文件**已有公网 URL**，而平台上传的是二进制流。
所以本地文件走 `file-urls/batch`（申请预签名地址后 PUT 上传）。

### 已知网络问题与对策

| 现象 | 原因 | 对策 |
|---|---|---|
| `SSL: UNEXPECTED_EOF_WHILE_READING` | CDN 域名（`cdn-mineru.openxlab.org.cn`）对**异步** httpx 的 TLS 栈不兼容 | CDN 下载改用**同步** httpx + `asyncio.to_thread` 包装，实测 1.2 秒下载成功 |
| 偶发 `ConnectError` | 国内到 AP 节点的连接重置 | 所有请求带 5-8 次指数退避重试 |
| 下载 zip 里哪个是正文 | 含 `full.md`、`content_list.json`、`layout.json`、图片等 | 优先取 `full.md`，否则取最大的 `.md` |

### 生效范围

- **知识库上传 PDF**（`POST /knowledge/docs/upload`）
- **简历批量导入 PDF**（`POST /talents/import`）

成功返回结构化 Markdown（标题层级、表格、多栏排版还原），失败自动降级本地兜底。

### 输出清洗

MinerU 返回的 Markdown 会先清洗再进切片链路：去图片占位、去 HTML 注释、压缩空行、去行尾空白。

## 四、方案 B：强化规则引擎

`app/ai/resume_parser.py`，纯函数、无依赖、无网络。

### 覆盖的写法

| 字段 | 覆盖 |
|---|---|
| 姓名 | `姓名：X` / `姓名 X` / `X 男｜23岁` / 行首孤立姓名 |
| 性别 | `性别：男` / `男｜23岁` / `女，28` / `男性` |
| 年龄 | `年龄：32` / `23岁` / `23 周岁` / `1995年3月生`（推算）/ `女，28` |
| 电话 | `13800138000` / `+86 138...` / 空格分隔 |
| 邮箱 | 标准邮箱 |
| 学历 | `学历：本科` / `博士`（无标签取文中最高） |
| 院校 | `毕业院校：X` / `XX大学` / `XX学院` |
| 专业 | `专业：X` / `XX专业` |
| 工作年限 | `8年工作经验` / `工作年限：8年` / `8 年经验` / 应届生→0 |

### 文本清洗（`clean_resume_text`）

去 markdown 标题/加粗/斜体、项目符号（`·` `•` `-` `*`）、分隔线、
装饰符号（`◆◇■□★☆→`）、方括号标记，压缩空行。

### 设计原则

* **宁可不抽，不要抽错** —— 置信度低的字段返回空，由人工补全
* 排除黑名单词（「个人简历」「求职意向」等不当姓名）
* 年龄限定 16-70 岁区间，超出视为异常

## 五、实测效果

用你提供的真实简历（含 markdown、符号、紧凑格式）：

```
输入：# 个人简历
      · 普通话二级乙等
      # HELLO
      张明 男｜23岁
      本科 · 华中科技大学 · 计算机科学与技术
      电话：13800138000
      5 年软件开发经验，熟悉 Python、FastAPI、机器学习

输出（B 方案，无 LLM）：
      姓名=张明  性别=male  年龄=23  电话=13800138000
      学历=本科  院校=华中科技大学  工作年限=5.0
      技能=[机器学习, Python, FastAPI]
      标签=[机器学习, Python, FastAPI, 骨干力量, 本科学历]
      九维画像综合分=62.2
```

**改造前：0 个字段。**

## 六、验收

```bash
cd backend
python tests/test_resume_parser.py    # 18 项：5 类真实简历 + 技能识别
python tests/test_rag_relevance.py    # 14 项：RAG 防幻觉
python scripts/smoke_api.py           # 42 项：全功能
```

## 七、本轮修的 3 个 bug

| # | 现象 | 根因 | 修复 |
|---|---|---|---|
| 1 | `talent_parse` Agent 跑完 output 为空 | 图里没有任何节点写 `state["output"]`（其他 4 个 Agent 都有）；`AgentSpec.run()` 只读图产出 | 新增 `finalize` 节点组装结构化结果 |
| 2 | 简历批量导入的 docx/pdf 从未生效 | `await load_document(...)` —— 对同步函数用 `await`，必抛异常后走纯文本兜底 | 改用 `load_document_async`（PDF/图片走 MinerU） |
| 3 | 「女，28」这种年龄解不出 | 年龄正则没覆盖「性别+逗号+数字」紧凑写法 | `extract_age` 增补第 4 条规则 |