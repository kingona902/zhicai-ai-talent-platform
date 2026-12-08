# 智才 · AI 数字化人才平台

面向企业人力资源场景的 AI 应用平台：把人才档案、简历解析、AI 测评、岗位匹配、培训学习、知识库问答和自然语言数据查询串成一条可走通的业务链路。

前端 React 18 + TypeScript + Vite，后端 FastAPI + SQLAlchemy 2.0（异步）+ LangChain / LangGraph，数据库默认 SQLite（零配置），生产可切 MySQL / PostgreSQL。

> 这是一个演示与学习用途的项目，所有业务数据均为虚构，不包含任何真实员工或求职者信息。

## 功能

| 模块 | 说明 |
| --- | --- |
| 人才档案 | 员工画像、技能标签、任职与部门归属、履历时间线 |
| 简历解析 | 支持格式化简历与自由文本（如「张明 男｜23岁」）抽取姓名、年龄、学历、院校、联系方式、技能 |
| AI 测评 | 题库、组卷、作答、主观题评分与成绩分析 |
| 岗位匹配 | 按技能、经验、学历多维打分并给出匹配理由 |
| 培训学习 | 课程、学习计划、进度跟踪 |
| 知识库问答 | RAG 检索 + 引用溯源，支持文档上传与索引重建 |
| 数据问答 | 自然语言转查询（NL2SQL），带权限与字段脱敏 |
| Agent 编排 | 基于 LangGraph 的多步任务编排，输出可追溯 |
| 权限体系 | RBAC + 数据范围（全公司 / 本部门 / 本人），接口级校验 |

## 技术栈

- **后端**：FastAPI、SQLAlchemy 2.0（async）、Alembic、Pydantic v2、Uvicorn
- **AI**：LangChain、LangGraph、OpenAI 兼容协议（可接任意兼容网关），无密钥时自动降级为本地启发式
- **前端**：React 18、TypeScript、Vite、Zustand、React Router、ECharts
- **存储**：SQLite（默认）/ MySQL / PostgreSQL；向量检索支持本地实现或 Milvus
- **部署**：Docker Compose（前端 Nginx + 后端 Uvicorn），GitHub Actions 跑测试与构建

## 快速开始

### Docker（推荐）

```bash
cp .env.example .env          # 填入 SECRET_KEY（≥32 位随机串）
docker compose up -d --build
```

打开 `http://localhost/`，后端健康检查 `http://localhost/health`。

### 本地开发

后端：

```bash
cd backend
python -m venv .venv && source .venv/Scripts/activate   # Windows
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

前端：

```bash
cd frontend
npm install
npm run dev        # 开发服务器，/api 代理到 127.0.0.1:8000
```

### 演示账号

| 账号 | 密码 | 角色 |
| --- | --- | --- |
| admin | Admin@2026 | 系统管理员 |
| hr | Hr@2026 | HR |
| manager | Manager@2026 | 部门管理者 |
| employee | Employee@2026 | 员工 |

## 目录结构

```
backend/
  app/
    ai/          LLM 接入、RAG、Agent、Skills、NL2SQL
    api/         路由层
    core/        配置、安全、限流、日志
    db/          引擎、模型基类、种子数据
    models/      ORM 模型
    schemas/     Pydantic 模型
    services/    业务服务
  tests/         后端测试
frontend/
  src/
    api/         接口封装
    pages/       页面
    components/  组件
    store/       状态管理
docs/architecture/  架构、数据库、接口设计文档
```

## 文档

`docs/architecture/` 下有三部分：

- `01_架构/` 总体架构、语料与解析策略
- `02_数据库/` 表设计与权限模型
- `03_接口/` 接口契约

## 说明

- 项目为演示性质，生产部署前请自行补充：真实数据库、Redis、对象存储、HTTPS、以及独立的密钥管理。
- 代码可自由阅读与学习；如需商用或二次分发，请先联系作者。
