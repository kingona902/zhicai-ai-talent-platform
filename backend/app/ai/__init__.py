# -*- coding: utf-8 -*-
"""AI 中台能力层：LLM / Embedding / 向量库 / RAG / Agents / Skills / NL2SQL / Dify。

模块地图
--------
=================  ==========================================================
``llm``            大模型统一接入（OpenAI 兼容 + 熔断/分级重试抖动 + 本地降级）
``embeddings``     Embedding（通义 text-embedding-v3 + 哈希 512 维本地降级）
``rerank``         Rerank（通义 gte-rerank-v2 / qwen3-rerank，失败保留融合序）
``vectorstore``    向量库（Milvus / 内存 numpy + JSON 持久化 + 元数据过滤）
``rag``            RAG 知识库：加载 / 语义切片 / 混合检索 / Rerank / 引用溯源
``agents``         LangGraph 风格图执行内核 + 五大 Agent
``skills``         Skills 组件库 + 可视化编排引擎
``nl2sql``         NL2SQL 问数 + 首页总览 + Word 报告生成
``dify``           AI 中台（模型/Prompt/知识库运维/应用发布/日志监控）
=================  ==========================================================

约定
----
* 所有对外函数 **永不因 AI 能力缺失而抛异常**：远程不可用一律降级本地实现。
* 所有返回值结构以 ``app.schemas`` 为唯一契约。
"""

from __future__ import annotations

__version__ = "1.0.0"

__all__ = [
    "llm",
    "embeddings",
    "rerank",
    "vectorstore",
    "rag",
    "agents",
    "skills",
    "nl2sql",
    "dify",
]
