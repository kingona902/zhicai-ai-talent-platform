# -*- coding: utf-8 -*-
"""Dify AI 中台契约 ``/ai/apps`` 等。

覆盖：模型接入管理、Prompt 版本管理/对比、知识库运维、应用发布、日志监控统计。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai import AiStats, ModelConfigOut, PromptOut


# ---------------------------------------------------------------------------
# 应用发布
# ---------------------------------------------------------------------------
class DifyAppOut(BaseModel):
    """已发布应用（Dify app）。

    契约 ``/ai/apps`` 返回清单；``app_type`` 覆盖 chat/chatflow/workflow/completion/text2sql。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str = ""
    name: str = ""
    app_type: str = Field(default="chatbot", description="chatbot/agent/workflow/completion/text2sql")
    mode: str = Field(default="chat", description="chat/completion/workflow")
    description: Optional[str] = None
    dify_app_id: Optional[str] = None
    is_published: bool = True
    publish_version: Optional[str] = None
    agent_type: Optional[str] = None
    kb_ids: List[int] = Field(default_factory=list)
    call_count: int = 0
    success_rate: Optional[float] = None
    avg_latency_ms: Optional[float] = None
    last_call_at: Optional[datetime] = None
    status: str = "enabled"
    icon: Optional[str] = None
    created_at: Optional[datetime] = None


class DifyAppCreate(BaseModel):
    """发布应用：把 Agent / RAG / NL2SQL 封装为 app。"""

    code: Optional[str] = None
    name: str = Field(min_length=1, max_length=128)
    app_type: str = Field(default="chatbot", description="chatbot/agent/workflow/completion/text2sql")
    mode: str = Field(default="chat", description="chat/completion/workflow")
    description: Optional[str] = None
    #: 封装来源（三选一）
    source: str = Field(
        default="agent",
        description="封装来源：agent（Agent 运行）/rag（知识库问答）/nl2sql（问数）",
    )
    agent_key: Optional[str] = Field(default=None, description="source=agent 时的契约 key")
    kb_ids: List[int] = Field(default_factory=list, description="source=rag 时的知识库")
    prompt_template_id: Optional[int] = None
    model_config_id: Optional[int] = None
    icon: Optional[str] = None
    publish: bool = True
    config: Dict[str, Any] = Field(default_factory=dict)


class DifyAppUpdate(BaseModel):
    """更新应用。"""

    name: Optional[str] = None
    description: Optional[str] = None
    is_published: Optional[bool] = None
    publish_version: Optional[str] = None
    kb_ids: Optional[List[int]] = None
    status: Optional[str] = None
    config: Optional[Dict[str, Any]] = None


class DifyAppRunReq(BaseModel):
    """调用应用入参。"""

    inputs: Dict[str, Any] = Field(default_factory=dict)
    question: Optional[str] = None
    conversation_id: Optional[str] = None
    stream: bool = False


class DifyAppRunResp(BaseModel):
    """调用应用应答。"""

    app_id: int
    app_code: str = ""
    answer: str = ""
    data: Dict[str, Any] = Field(default_factory=dict)
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    latency_ms: int = 0
    mode: str = Field(default="local", description="local/dify_proxy")
    conversation_id: Optional[str] = None


# ---------------------------------------------------------------------------
# 知识库运维
# ---------------------------------------------------------------------------
class DifyKbBindingOut(BaseModel):
    """Dify 知识库绑定。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    app_id: Optional[int] = None
    kb_id: int
    kb_name: Optional[str] = None
    dify_kb_id: str = ""
    dify_dataset_name: Optional[str] = None
    milvus_collection: Optional[str] = None
    embedding_model: Optional[str] = None
    sync_status: str = "synced"
    last_sync_at: Optional[datetime] = None
    doc_count: int = 0


class KbOpsReq(BaseModel):
    """知识库运维操作入参（切片参数 / embedding 切换 / 检索参数）。"""

    kb_id: int
    chunk_size: Optional[int] = Field(default=None, ge=50, le=2000)
    chunk_overlap: Optional[int] = Field(default=None, ge=0, le=500)
    embedding_model: Optional[str] = None
    embedding_dim: Optional[int] = None
    top_k: Optional[int] = Field(default=None, ge=1, le=50)
    score_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    rerank_enabled: Optional[bool] = None
    retrieval_mode: Optional[str] = None
    rebuild_index: bool = Field(default=False, description="是否重建全部切片与向量")


class KbOpsResult(BaseModel):
    """知识库运维结果。"""

    kb_id: int
    success: bool = True
    doc_count: int = 0
    chunk_count: int = 0
    reindexed_docs: int = 0
    embedding_model: Optional[str] = None
    embedding_dim: Optional[int] = None
    vector_count: int = 0
    duration_ms: int = 0
    warnings: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 中台总览
# ---------------------------------------------------------------------------
class PlatformOverview(BaseModel):
    """Dify 中台管控台总览。"""

    model_config = ConfigDict(from_attributes=True)

    model_count: int = 0
    prompt_count: int = 0
    app_count: int = 0
    kb_count: int = 0
    agent_count: int = 0
    skill_count: int = 0
    vector_count: int = 0
    stats: Optional[AiStats] = None
    models: List[ModelConfigOut] = Field(default_factory=list)
    prompts: List[PromptOut] = Field(default_factory=list)
    apps: List[DifyAppOut] = Field(default_factory=list)
    health: Dict[str, str] = Field(default_factory=dict)


class MonitorQuery(BaseModel):
    """日志监控查询入参。"""

    scene: Optional[str] = None
    call_type: Optional[str] = None
    status: Optional[str] = None
    model_name: Optional[str] = None
    user_id: Optional[int] = None
    days: int = Field(default=7, ge=1, le=90)


#: 契约别名：应用清单 = DifyAppOut
AppItem = DifyAppOut

__all__ = [
    "DifyAppOut",
    "DifyAppCreate",
    "DifyAppUpdate",
    "DifyAppRunReq",
    "DifyAppRunResp",
    "DifyKbBindingOut",
    "KbOpsReq",
    "KbOpsResult",
    "PlatformOverview",
    "MonitorQuery",
    "AppItem",
]
