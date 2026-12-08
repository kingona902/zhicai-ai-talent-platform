# 语料管理：为什么外置 + 如何维护

> 决策：2026-10-20（用户拍板 A+C）
> 问题：制度/岗位说明书/培训讲义/测评题目原先硬编码在 Python 源码里，改一个字要改代码、提 PR、重新部署，且与需求「知识库可视化运维」的定位冲突。

## 一、A：语料外置

### 位置与格式

```
backend/data/seed_docs/
├── policy/DOC001.md … DOC012.md      企业人才制度（12 篇，KB001）
├── position/DOC101.md … DOC112.md    岗位说明书（12 篇，KB002 用前 6 篇）
├── training/DOC201.md … DOC204.md    培训讲义（4 篇，KB003）
└── assessment/ASM*.json              测评题库（6 卷 / 30 题）
```

文件格式为 **Markdown + front-matter**（元数据用 JSON 承载，不引入 YAML 依赖）：

```markdown
---
meta: {"doc_no": "DOC001", "title": "人才发展管理办法", "author": "党委组织部（人力资源部）", "keywords": ["人才发展","职称评定"]}
---

第一章 总则
第一条 为深入实施人才强企战略……
```

### 运维操作

| 场景 | 做法 |
|---|---|
| 修改制度正文 | 直接编辑 `data/seed_docs/policy/DOCxxx.md`，重跑灌库 |
| 新增制度 | 复制一份改内容，`doc_no` 换新值 |
| 调整题库 | 编辑 `assessment/ASM*.json` 的 `questions` 数组 |
| 生效 | 删除 `data/app.db` 后重跑 `python -c "import asyncio; from app.db.seed import main; asyncio.run(main())"` |

**常规修订建议走后台接口**（支持版本链、自动切片、无需重灌），文件方式用于**初始化**与**批量导入**。

### 读取链路

`app/db/seed_docs.py` 提供加载器，`app/db/seed.py` 优先读文件、文件缺失时**回退到代码内置数据**（向后兼容，不会因误删文件导致启动失败）。

```python
# app/db/seed.py
_POLICY_DOCS = _seed_docs.policy_docs() or _POLICY_FALLBACK
_ASSESSMENTS = _seed_docs.assessment_papers() or ASSESSMENTS
```

工具：`python -m app.db.export_seed_docs`（从旧代码导出为文件，一次性迁移用）

### 仍留在代码里的数据（有意为之）

| 数据 | 原因 |
|---|---|
| 部门、岗位、角色、权限点 | 系统初始化配置，不属业务语料 |
| 枚举常量（学历/职级/绩效等级） | 数据字典，应有独立的配置界面 |
| 员工档案 53 条 | 演示数据；生产应由 HR 录入或批量导入 |
| **岗位需求完整结构**（含 competency_model 等） | 语料文件只保留知识库入库所需字段；岗位需求请走「岗位管理」接口维护 |

## 二、C：知识库管理闭环

### 1. 文档版本链

上传时传 `doc_code` 即启用版本链：

```bash
POST /api/v1/knowledge/docs/upload
  file=@制度.md
  kb_id=1
  doc_code=人才发〔2026〕1号    # 同文号再次上传 → 自动升版
  effective_date=2026-07-01
  supersede=true              # 旧版本标记 is_latest=false
```

行为：
- 首次上传 → `V1.0`，`is_latest=true`
- 同 `doc_code` 再上传 → 自动递增 `V2.0`，旧版 `is_latest=false`
- `supersede=false` → 保留为并行版本（同一制度的不同适用分支）

查询版本链：`GET /api/v1/knowledge/docs/{doc_id}/versions`

### 2. 检索参数在线调优

```bash
POST /api/v1/knowledge/bases/{kb_id}/tuning
{ "chunk_size": 500, "chunk_overlap": 100,
  "top_k": 8, "score_threshold": 0.3, "retrieval_mode": "hybrid" }
```

可调项：`chunk_size` `chunk_overlap` `top_k` `score_threshold` `retrieval_mode` `embedding_dim`。

### 3. 重建向量索引

```bash
POST /api/v1/knowledge/bases/{kb_id}/reindex
```

**只重建最新版文档**，历史版本保留但不进索引 —— 避免同一制度的多个版本同时被召回造成答案冲突。同时清理非最新版的残留切片。

改完切片参数或换 Embedding 模型后调用。

### 4. 权限

三个接口均为 `kb:manage`（仅 admin、hr），manager 与 employee 调用返回 403。

## 三、验收

```bash
cd backend
python scripts/verify_corpus_and_kb.py   # 14 项断言：A 语料外置 + C 版本/调优/重建
python scripts/verify_permissions.py      # 18 项断言：四角色边界
python scripts/smoke_api.py               # 42 项断言：全功能冒烟
python tests/test_rag_relevance.py        # 14 项断言：RAG 防幻觉
```

## 四、踩坑记录

| 现象 | 根因 | 处理 |
|---|---|---|
| 同 `doc_code` 二次上传报唯一约束冲突 | 版本链把 `doc_no` 设成了 `doc_code`，而 `(kb_id, doc_no)` 唯一 | 版本链内 `doc_no` 独立编号，`doc_code` 仅作业务文号 |
| 改库后接口仍按旧权限放行 | 后端运行时改数据库，进程内 ORM 身份缓存未刷新 | **改权限必须先停后端**，执行 `rebuild_permissions.py` 后再启动 |
| `reindex` 报 `cannot import name 'COLLECTION'` | 常量在 `rag.py` 而非 `vectorstore.py` | 从 `app.ai.rag` 导入 |