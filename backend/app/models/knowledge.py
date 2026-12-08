# -*- coding: utf-8 -*-
"""RAG 知识库 / 文档 / 切片 / 会话 / 引用模型。

表清单
------
* ``knowledge_bases``  知识库（制度/岗位说明书/培训课件/简历库/项目案例/测评标准）
* ``knowledge_docs``   知识文档（正文全文，可直接被 LangChain 切片）
* ``doc_chunks``       文档切片（含向量库主键、向量摘要、切片元数据）
* ``chat_sessions``    智能问答会话（多轮、记忆、权限范围）
* ``chat_messages``    会话消息（user/assistant/tool，含 token 与耗时）
* ``chat_citations``   回答引用（溯源到文档切片，杜绝幻觉）
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.mixins import (
    AuditMixin,
    CommonStatus,
    DocType,
    KnowledgeBaseType,
    MessageRole,
    SessionStatus,
    TimestampMixin,
    VisibilityScope,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.models.user import Department, User


class KnowledgeBase(Base, AuditMixin):
    """知识库。"""

    __tablename__ = "knowledge_bases"
    __table_args__ = (
        UniqueConstraint("code", name="uq_knowledge_bases_code"),
        Index("ix_knowledge_bases_kb_type", "kb_type"),
        Index("ix_knowledge_bases_visibility", "visibility"),
        {"comment": "知识库表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="知识库 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="知识库编码（唯一，如 KB001）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="知识库名称")
    kb_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=KnowledgeBaseType.POLICY, server_default=KnowledgeBaseType.POLICY,
        comment="类型：policy(制度)/position(岗位说明书)/training(培训课件)/resume(简历库)/project(项目案例)/standard(测评标准)/other",
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="知识库说明")
    cover_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="封面图 URL")
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default=VisibilityScope.PUBLIC, server_default=VisibilityScope.PUBLIC,
        comment="可见范围：public/hr/manager/admin/private",
    )
    allowed_roles: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="允许访问的角色编码 JSON 数组")
    allowed_dept_ids: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="允许访问的部门 ID JSON 数组（空=不限）")

    # 检索参数（Dify / 本地 RAG 共用）
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False, default=320, server_default="320", comment="切片长度（字符）")
    chunk_overlap: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60", comment="切片重叠长度")
    embedding_model: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="Embedding 模型名")
    embedding_dim: Mapped[int] = mapped_column(Integer, nullable=False, default=256, server_default="256", comment="向量维度")
    top_k: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5", comment="默认召回条数")
    score_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.25, server_default="0.25", comment="召回分数阈值")
    rerank_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否开启重排")
    milvus_collection: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Milvus 集合名")
    dify_kb_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Dify 平台知识库 ID")
    retrieval_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="hybrid", server_default="hybrid",
        comment="检索模式：semantic(语义)/keyword(关键词)/hybrid(混合)",
    )

    # 统计
    doc_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="文档数")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="切片数")
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="累计命中次数")
    owner_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="知识库负责人用户 ID")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    docs: Mapped[List["KnowledgeDoc"]] = relationship(
        "KnowledgeDoc", back_populates="knowledge_base", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<KnowledgeBase {self.id} {self.name}>"


class KnowledgeDoc(Base, AuditMixin):
    """知识文档（正文全量留存，供切片与全文检索）。"""

    __tablename__ = "knowledge_docs"
    __table_args__ = (
        UniqueConstraint("kb_id", "doc_no", name="uq_knowledge_docs_kb_doc_no"),
        Index("ix_knowledge_docs_kb_id", "kb_id"),
        Index("ix_knowledge_docs_doc_type", "doc_type"),
        Index("ix_knowledge_docs_category", "category"),
        Index("ix_knowledge_docs_status", "status"),
        {"comment": "知识文档表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="文档 ID")
    kb_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, comment="知识库 ID"
    )
    doc_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="文档编号（库内唯一，如 DOC001）")
    title: Mapped[str] = mapped_column(String(255), nullable=False, comment="文档标题")
    doc_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DocType.DOCX, server_default=DocType.DOCX,
        comment="文件类型：pdf/docx/xlsx/txt/md/html/image",
    )
    category: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="文档分类（如 人才制度/培养方案）")
    doc_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="制度文号，如 人才发〔2026〕1号")
    version: Mapped[str] = mapped_column(String(16), nullable=False, default="V1.0", server_default="V1.0", comment="版本号")
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="文档正文（纯文本，800-1500 字以上，供切片）")
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="文档摘要（AI 生成）")
    keywords: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="关键词 JSON 数组")
    file_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="原始文件存储路径")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="文件大小（字节）")
    file_md5: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="文件 MD5")
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="字数")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="已生成切片数")
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default=VisibilityScope.PUBLIC, server_default=VisibilityScope.PUBLIC,
        comment="可见范围（可覆盖知识库级）",
    )
    allowed_roles: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="允许访问角色 JSON 数组")
    dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, comment="归属部门 ID"
    )
    effective_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="生效日期")
    expire_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="失效日期")
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否最新版本")
    parse_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="success", server_default="success",
        comment="解析状态：pending/parsing/success/failed",
    )
    index_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="indexed", server_default="indexed",
        comment="向量索引状态：pending/indexing/indexed/failed",
    )
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="被引用次数")
    author: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="起草/发布单位")
    tags: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="标签 JSON 数组")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="排序序号")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )
    uploader_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="上传人用户 ID")

    knowledge_base: Mapped["KnowledgeBase"] = relationship("KnowledgeBase", back_populates="docs", lazy="noload")
    chunks: Mapped[List["DocChunk"]] = relationship(
        "DocChunk", back_populates="doc", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<KnowledgeDoc {self.id} {self.title}>"


class DocChunk(Base, TimestampMixin):
    """文档切片（RAG 检索的最小单元）。"""

    __tablename__ = "doc_chunks"
    __table_args__ = (
        UniqueConstraint("doc_id", "chunk_index", name="uq_doc_chunks_doc_index"),
        Index("ix_doc_chunks_doc_id", "doc_id"),
        Index("ix_doc_chunks_kb_id", "kb_id"),
        Index("ix_doc_chunks_vector_id", "vector_id"),
        {"comment": "文档切片表（RAG 检索单元）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="切片 ID")
    doc_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("knowledge_docs.id", ondelete="CASCADE"), nullable=False, comment="文档 ID"
    )
    kb_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, comment="知识库 ID（冗余便于检索）"
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="切片序号（从 0 开始）")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="切片文本内容")
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="切片字符数")
    token_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="切片 token 数（估算）")
    section_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="所属章节标题")
    vector_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="向量库主键（Milvus PK）")
    vector_dim: Mapped[int] = mapped_column(Integer, nullable=False, default=256, server_default="256", comment="向量维度")
    embedding_model: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="Embedding 模型")
    vector_norm: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="向量模长（用于快速余弦相似度）")
    keywords: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="切片关键词 JSON 数组（关键词召回用）")
    meta_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="切片元数据 JSON（页码/标题路径等）")
    is_indexed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否已入向量库")
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="被召回次数")

    doc: Mapped["KnowledgeDoc"] = relationship("KnowledgeDoc", back_populates="chunks", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DocChunk doc={self.doc_id} #{self.chunk_index}>"


class ChatSession(Base, AuditMixin):
    """智能问答会话（多轮对话 + 上下文记忆）。"""

    __tablename__ = "chat_sessions"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_chat_sessions_session_id"),
        Index("ix_chat_sessions_user_id", "user_id"),
        Index("ix_chat_sessions_kb_id", "kb_id"),
        Index("ix_chat_sessions_scene", "scene"),
        {"comment": "问答会话表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="会话 ID")
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="会话业务 ID（UUID，唯一）")
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="会话标题（首问摘要）")
    scene: Mapped[str] = mapped_column(
        String(32), nullable=False, default="rag_qa", server_default="rag_qa",
        comment="场景：rag_qa(知识问答)/talent_qa(人才问询)/data_qa(NL2SQL)/resume_parse/other",
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, comment="所属用户 ID"
    )
    employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联人才档案 ID（个人档案问答）")
    kb_ids: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="使用到的知识库 ID JSON 数组")
    kb_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="主知识库 ID")
    agent_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联 Agent 运行 ID")
    dify_conversation_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Dify 会话 ID")
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="消息数")
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="累计 token 消耗")
    memory_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="上下文记忆 JSON（LangGraph 状态片段）")
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否置顶")
    is_satisfied: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, comment="用户是否满意（反馈）")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=SessionStatus.ACTIVE, server_default=SessionStatus.ACTIVE,
        comment="状态：active/archived/closed",
    )
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="最后消息时间")
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="客户端 IP")

    messages: Mapped[List["ChatMessage"]] = relationship(
        "ChatMessage", back_populates="session", cascade="all, delete-orphan", lazy="noload",
        order_by="ChatMessage.id",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ChatSession {self.session_id}>"


class ChatMessage(Base, TimestampMixin):
    """会话消息。"""

    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_session_id", "session_id"),
        Index("ix_chat_messages_role", "role"),
        {"comment": "会话消息表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="消息 ID")
    session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, comment="会话 ID（FK）"
    )
    session_biz_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="会话业务 ID（冗余）")
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, default=MessageRole.USER, server_default=MessageRole.USER,
        comment="角色：system/user/assistant/tool",
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="消息内容（Markdown）")
    content_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="text", server_default="text",
        comment="内容类型：text/markdown/chart/table/form",
    )
    model_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="生成该消息的模型")
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="输入 token")
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="输出 token")
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="总 token")
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="响应耗时（毫秒）")
    retrieval_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="召回切片数")
    is_stream: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否流式生成")
    is_error: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否错误消息")
    error_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="错误信息")
    chart_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="图表配置 JSON（NL2SQL 出图）")
    data_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="结构化数据 JSON（表格/查询结果）")
    feedback: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="用户反馈：like/dislike")
    agent_step_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联 Agent 步骤 ID")

    session: Mapped["ChatSession"] = relationship("ChatSession", back_populates="messages", lazy="noload")
    citations: Mapped[List["ChatCitation"]] = relationship(
        "ChatCitation", back_populates="message", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ChatMessage {self.role} session={self.session_id}>"


class ChatCitation(Base, TimestampMixin):
    """回答引用（溯源到知识库文档切片，杜绝幻觉）。"""

    __tablename__ = "chat_citations"
    __table_args__ = (
        Index("ix_chat_citations_message_id", "message_id"),
        Index("ix_chat_citations_doc_id", "doc_id"),
        Index("ix_chat_citations_chunk_id", "chunk_id"),
        {"comment": "问答引用溯源表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="引用 ID")
    message_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False, comment="消息 ID"
    )
    session_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="会话 ID（冗余）")
    chunk_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("doc_chunks.id", ondelete="SET NULL"), nullable=True, comment="切片 ID"
    )
    doc_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("knowledge_docs.id", ondelete="SET NULL"), nullable=True, comment="文档 ID"
    )
    kb_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="知识库 ID")
    doc_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="文档标题（冗余便于展示）")
    doc_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="文档编号（冗余）")
    chunk_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="切片序号")
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="引用原文片段")
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="相似度得分")
    rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="召回排名")
    source_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="rag", server_default="rag", comment="来源类型：rag/vector/sql/web"
    )

    message: Mapped["ChatMessage"] = relationship("ChatMessage", back_populates="citations", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ChatCitation msg={self.message_id} doc={self.doc_id} score={self.score}>"


__all__ = ["KnowledgeBase", "KnowledgeDoc", "DocChunk", "ChatSession", "ChatMessage", "ChatCitation"]
