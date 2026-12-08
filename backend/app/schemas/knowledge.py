# -*- coding: utf-8 -*-
"""知识库与 RAG 契约 ``/knowledge``。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeBaseOut(BaseModel):
    """知识库（前端 ``KnowledgeBase``）。

    契约里的 ``level`` 对应 ORM 的 ``visibility``（public/hr/manager/admin/private）。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str = ""
    name: str = ""
    description: str = ""
    level: str = Field(default="public", description="可见范围，对应 visibility")
    doc_count: int = 0
    chunk_count: int = 0
    updated_at: Optional[datetime] = None
    #: 扩展
    kb_type: str = "policy"
    visibility: str = "public"
    chunk_size: int = 320
    chunk_overlap: int = 60
    embedding_model: Optional[str] = None
    embedding_dim: int = 256
    top_k: int = 5
    score_threshold: float = 0.25
    rerank_enabled: bool = True
    retrieval_mode: str = "hybrid"
    milvus_collection: Optional[str] = None
    status: str = "enabled"


class KnowledgeBaseCreate(BaseModel):
    """新建知识库。"""

    code: Optional[str] = None
    name: str = Field(min_length=1, max_length=128)
    description: Optional[str] = None
    kb_type: str = "policy"
    level: str = Field(default="public", description="可见范围 public/hr/manager/admin/private")
    chunk_size: int = Field(default=320, ge=50, le=2000)
    chunk_overlap: int = Field(default=60, ge=0, le=500)
    embedding_model: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=50)
    score_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    rerank_enabled: bool = True
    retrieval_mode: str = Field(default="hybrid", description="semantic/keyword/hybrid")
    allowed_roles: List[str] = Field(default_factory=list)
    allowed_dept_ids: List[int] = Field(default_factory=list)


class KnowledgeBaseUpdate(BaseModel):
    """更新知识库。"""

    name: Optional[str] = None
    description: Optional[str] = None
    kb_type: Optional[str] = None
    level: Optional[str] = None
    chunk_size: Optional[int] = None
    chunk_overlap: Optional[int] = None
    top_k: Optional[int] = None
    score_threshold: Optional[float] = None
    rerank_enabled: Optional[bool] = None
    retrieval_mode: Optional[str] = None
    status: Optional[str] = None


class KnowledgeDocOut(BaseModel):
    """知识文档（前端 ``KnowledgeDoc``）。

    ``filename`` 对应 ORM ``file_path`` 的 basename / ``doc_no``；``size`` 对应 ``file_size``。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    kb_id: int
    title: str = ""
    filename: str = ""
    file_type: str = Field(default="docx", description="对应 doc_type")
    size: int = Field(default=0, description="字节，对应 file_size")
    chunk_count: int = 0
    status: str = "enabled"
    created_at: Optional[datetime] = None
    #: 扩展
    doc_no: str = ""
    doc_code: Optional[str] = None
    category: Optional[str] = None
    version: str = "V1.0"
    summary: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    word_count: int = 0
    visibility: str = "public"
    parse_status: str = "success"
    index_status: str = "indexed"
    hit_count: int = 0
    author: Optional[str] = None
    tags: List[str] = Field(default_factory=list)


class KnowledgeDocDetail(KnowledgeDocOut):
    """文档详情（含正文与切片）。"""

    content: Optional[str] = None
    chunks: List["DocChunkOut"] = Field(default_factory=list)


class DocChunkOut(BaseModel):
    """文档切片。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    doc_id: int
    kb_id: int
    chunk_index: int = 0
    content: str = ""
    char_count: int = 0
    section_title: Optional[str] = None
    vector_id: Optional[str] = None
    vector_dim: int = 256
    keywords: List[str] = Field(default_factory=list)
    meta_json: Dict[str, Any] = Field(default_factory=dict)
    is_indexed: bool = True
    hit_count: int = 0


class Citation(BaseModel):
    """回答引用（前端 ``Citation``）—— RAG 必须 100% 带引用。"""

    model_config = ConfigDict(from_attributes=True)

    index: int = Field(description="引用序号，对应正文里的 [1][2]")
    doc_id: int
    doc_title: str = ""
    chunk_text: str = ""
    score: float = 0.0
    page: Optional[int] = None
    #: 扩展（溯源信息）
    chunk_id: Optional[int] = None
    kb_id: Optional[int] = None
    doc_no: Optional[str] = None
    chunk_index: Optional[int] = None
    section_title: Optional[str] = None
    rank: Optional[int] = None


class RagAnswer(BaseModel):
    """RAG 问答结果（契约 + 前端 ``RagAnswer``）。"""

    model_config = ConfigDict(from_attributes=True)

    answer: str = ""
    citations: List[Citation] = Field(default_factory=list)
    latency_ms: int = 0
    mode: str = Field(default="hybrid", description="hybrid/semantic/keyword/refuse")
    session_id: Union[int, str, None] = None
    retrieved: int = Field(default=0, description="召回切片数")
    #: 扩展
    question: str = ""
    refused: bool = False
    model: Optional[str] = None
    tokens: int = 0
    suggestions: List[str] = Field(default_factory=list, description="无命中时的引导建议")


class KnowledgeQueryReq(BaseModel):
    """RAG 问答入参。"""

    question: str = Field(min_length=1, max_length=1000)
    kb_ids: List[int] = Field(default_factory=list)
    session_id: Optional[Union[int, str]] = None
    stream: bool = False
    top_k: int = Field(default=5, ge=1, le=50)
    score_threshold: Optional[float] = None
    employee_id: Optional[int] = Field(default=None, description="单档案问答时限定人才")


class ChatMessageOut(BaseModel):
    """会话消息。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: Optional[int] = None
    role: str = "user"
    content: str = ""
    citations: List[Citation] = Field(default_factory=list)
    latency_ms: Optional[int] = None
    retrieval_count: int = 0
    created_at: Optional[datetime] = None
    is_error: bool = False
    data_json: Optional[Dict[str, Any]] = None
    chart_json: Optional[Dict[str, Any]] = None


class ChatSessionOut(BaseModel):
    """会话（前端 ``ChatSession``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str = ""
    created_at: Optional[datetime] = None
    message_count: int = 0
    #: 扩展
    session_id: str = ""
    scene: str = "rag_qa"
    kb_ids: List[int] = Field(default_factory=list)
    last_message_at: Optional[datetime] = None
    status: str = "active"
    messages: List[ChatMessageOut] = Field(default_factory=list)


class UploadResult(BaseModel):
    """文档上传入库结果。"""

    doc_id: int
    kb_id: int
    title: str = ""
    doc_type: str = "docx"
    chunk_count: int = 0
    char_count: int = 0
    word_count: int = 0
    index_status: str = "indexed"
    parse_mode: str = "local"
    duration_ms: int = 0
    warnings: List[str] = Field(default_factory=list)
    preview: str = ""


class IndexDocumentReq(BaseModel):
    """重新切片入库入参。"""

    kb_id: int
    doc_id: Optional[int] = None
    chunk_size: Optional[int] = None
    chunk_overlap: Optional[int] = None


class DocSplitPreview(BaseModel):
    """切片预览（不写入数据库）。"""

    doc_title: str = ""
    chunk_size: int = 320
    chunk_overlap: int = 60
    chunks: List[Dict[str, Any]] = Field(default_factory=list)
    total_chars: int = 0


class RagStreamEvent(BaseModel):
    """SSE 事件（契约：type ∈ start|node|token|citation|chart|end|error）。"""

    type: str = Field(description="start/node/token/citation/end/error")
    data: Optional[Any] = None
    #: token 事件用
    delta: Optional[str] = None
    #: citation 事件用
    citation: Optional[Citation] = None
    #: end 事件用
    latency_ms: Optional[int] = None
    mode: Optional[str] = None
    session_id: Optional[Union[int, str]] = None


KnowledgeDocDetail.model_rebuild()

__all__ = [
    "KnowledgeBaseOut",
    "KnowledgeBaseCreate",
    "KnowledgeBaseUpdate",
    "KnowledgeDocOut",
    "KnowledgeDocDetail",
    "DocChunkOut",
    "Citation",
    "RagAnswer",
    "KnowledgeQueryReq",
    "ChatMessageOut",
    "ChatSessionOut",
    "UploadResult",
    "IndexDocumentReq",
    "DocSplitPreview",
    "RagStreamEvent",
]
