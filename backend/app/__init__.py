# -*- coding: utf-8 -*-
"""企业级 AI 数字化人才智能平台 —— 后端应用包。

分层结构：
    app.core    基础设施（配置/安全/依赖注入/统一响应/异常/日志/限流熔断）
    app.db      数据存储层（异步引擎、声明式基类、建表、种子数据）
    app.models  ORM 对象映射（业务主数据 + 分析宽表 + 时序行为）
    app.schemas Pydantic 契约层
    app.api     服务接口层（统一前缀 /api/v1）
    app.ai      AI 中台（LLM/Embedding/RAG/Agent/Skills/NL2SQL/Dify）
"""

__version__ = "1.0.0"
__app_name__ = "AI 数字化人才智能平台"
